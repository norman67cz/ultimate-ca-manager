"""Owner policy decisions are separate from scanner findings and never rewrite them."""
import copy
import hashlib
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/ci'))
from active24_ci import file_hash
import active24_risk as risk
from active24_risk import check, evaluate, freshness
from active24_approval import DOCUMENT, owner_pointer
from tests.workflow_support import load
from active24_scan import seal
from tests.test_active24_scan import candidate_fixture, ROOT


@pytest.fixture(autouse=True)
def synthetic_reviewed_unknown(monkeypatch):
    key = ('image-scan.json', 'debian', 'fixture', 'CVE-fixture', 'fixture', '1.0')
    value = {'severity': 'UNKNOWN', 'fixed_version': ''}
    monkeypatch.setattr(risk, 'REVIEWED_UNKNOWN', frozenset({risk.unknown_fingerprint(key, value)}))


def bundle_fixture(candidate, scan_hash):
    return {'schema': 1, 'context': candidate['context'], 'image_digest': candidate['oci']['root_digest'],
            'scan_sha256': scan_hash, 'decisions': [], 'source_review': {
                'sha': candidate['sha'], 'upstream_high_critical_analyzed': True,
                'active24_proven_high_critical_fixed': True, 'no_unresolved_exploitable_findings': True,
                'evidence_reference': 'synthetic-source-review', 'evidence_sha256': 'e'*64}}


def review_fixture(candidate, scan_hash):
    raw = json.dumps(bundle_fixture(candidate, scan_hash)).encode()
    review = [{'state': 'approved', 'user': {'login': 'norman67cz', 'type': 'User', 'id': 76921035},
               'environments': [{'name': 'active24-production', 'id': 31022146118}],
               'comment': json.dumps({'schema': 1, 'artifact_id': 123, 'artifact_run_id': 456,
                                      'sha256': hashlib.sha256(raw).hexdigest()})}]
    return review, raw


def add_finding(out, severity='CRITICAL', frontend=False):
    name = 'frontend-scan.json' if frontend else 'image-scan.json'
    data = json.loads((out / name).read_text())
    result = data['Results'][0]
    result['Vulnerabilities'] = [{'VulnerabilityID': 'CVE-fixture', 'PkgName': 'fixture',
                                'InstalledVersion': '1.0', 'Severity': severity}]
    (out / name).write_text(json.dumps(data))
    return [name, result['Type'], result['Target'], 'CVE-fixture', 'fixture', '1.0']


def decision(key, severity='CRITICAL', kind='acceptance'):
    now = datetime.now(timezone.utc)
    return dict(finding=key, severity=severity, fixed_version='', scope='public-image', kind=kind,
                exposure='low', supported_fix='none', new_finding_reviewed=True,
                evidence={'reference': 'synthetic-assessment', 'sha256': 'e'*64},
                assessed_at=now.isoformat(), expires_at=(now+timedelta(days=14 if severity == 'CRITICAL' else 30)).isoformat())


def setup(out, severity='CRITICAL', frontend=False):
    candidate = candidate_fixture(out)
    key = add_finding(out, severity, frontend)
    seal(out, ROOT / 'frontend/package-lock.json')
    scan_hash = file_hash(out / 'security-evidence.json')
    bundle = bundle_fixture(candidate, scan_hash)
    return candidate, key, bundle, scan_hash


@pytest.mark.parametrize('frontend', [False, True])
def test_external_high_is_recorded_without_individual_exception(tmp_path, frontend):
    candidate, key, bundle, scan_hash = setup(tmp_path, 'HIGH', frontend)
    before = (tmp_path / key[0]).read_bytes()
    result = evaluate(tmp_path, candidate, bundle, scan_hash)
    assert result['acceptances'] == 0 and result['corrections'] == 0
    assert result['external_findings'][0]['severity'] == 'HIGH'
    assert result['external_findings'][0]['origin'] == 'A'
    assert result['external_findings'][0]['new_or_uncomparable'] is True
    assert (tmp_path / key[0]).read_bytes() == before


def test_critical_still_requires_individual_owner_decision(tmp_path):
    candidate, key, bundle, scan_hash = setup(tmp_path)
    with pytest.raises(ValueError, match='lack individual'): evaluate(tmp_path, candidate, bundle, scan_hash)
    bundle['decisions'] = [decision(key)]
    assert evaluate(tmp_path, candidate, bundle, scan_hash)['acceptances'] == 1


def test_correction_is_distinct_from_acceptance_and_does_not_change_raw_report(tmp_path):
    candidate, key, bundle, scan_hash = setup(tmp_path)
    before = (tmp_path / key[0]).read_bytes()
    record = decision(key, kind='correction')
    record.update(exposure='not_applicable', correction_reason='component_absent')
    bundle['decisions'] = [record]
    result = evaluate(tmp_path, candidate, bundle, scan_hash)
    assert result['corrections'] == 1 and result['acceptances'] == 0
    assert (tmp_path / key[0]).read_bytes() == before


@pytest.mark.parametrize('field,value', [
    ('scope', 'private-installation'), ('exposure', 'exploitable'), ('exposure', 'unknown'),
    ('supported_fix', 'available'), ('severity', 'HIGH'), ('fixed_version', '2.0'),
    ('new_finding_reviewed', False), ('kind', 'assessment'), ('evidence', {}),
    ('expires_at', '2000-01-01T00:00:00Z'), ('assessed_at', '2000-01-01T00:00:00Z'),
    ('expires_at', '2100-01-01T00:00:00Z'), ('expires_at', '2026-01-01'),
])
def test_invalid_risk_decisions_fail_closed(tmp_path, field, value):
    candidate, key, bundle, scan_hash = setup(tmp_path)
    record = decision(key); record[field] = value
    bundle['decisions'] = [record]
    with pytest.raises(ValueError): evaluate(tmp_path, candidate, bundle, scan_hash)


@pytest.mark.parametrize('severity', ['HIGH', 'CRITICAL'])
def test_documented_exploitability_blocks_even_external_high(tmp_path, severity):
    candidate, key, bundle, scan_hash = setup(tmp_path, severity)
    record = decision(key, severity); record['exposure'] = 'exploitable'
    bundle['decisions'] = [record]
    with pytest.raises(ValueError, match='R01/R02'): evaluate(tmp_path, candidate, bundle, scan_hash)


@pytest.mark.parametrize('kind', ['acceptance', 'correction'])
def test_changed_available_fix_requires_reassessment(tmp_path, kind):
    candidate, key, bundle, scan_hash = setup(tmp_path)
    record = decision(key, kind=kind)
    bundle['decisions'] = [record]
    data = json.loads((tmp_path / key[0]).read_text())
    data['Results'][0]['Vulnerabilities'][0]['FixedVersion'] = '2.0'
    (tmp_path / key[0]).write_text(json.dumps(data))
    with pytest.raises(ValueError, match='fix state changed'): evaluate(tmp_path, candidate, bundle, scan_hash)


@pytest.mark.parametrize('field,value', [('image_digest','sha256:'+'f'*64), ('scan_sha256','f'*64),
    ('context',{}), ('decisions',None), ('source_review',{})])
def test_other_image_run_scan_or_missing_source_review_is_rejected(tmp_path, field, value):
    candidate, key, bundle, scan_hash = setup(tmp_path)
    bundle['decisions'] = [decision(key)]; bundle[field] = value
    with pytest.raises(ValueError): evaluate(tmp_path, candidate, bundle, scan_hash)


def test_duplicate_decision_fails(tmp_path):
    candidate, key, bundle, scan_hash = setup(tmp_path)
    bundle['decisions'] = [decision(key)] * 2
    with pytest.raises(ValueError, match='Duplicate'): evaluate(tmp_path, candidate, bundle, scan_hash)


@pytest.mark.parametrize('damage', ['user', 'bot', 'rejected', 'environment', 'missing', 'duplicate', 'comment'])
def test_authentication_requires_actual_owner_environment_review(damage):
    review, _ = review_fixture({'context': {}, 'sha': 'a'*40, 'oci': {'root_digest':'sha256:'+'b'*64}}, 'c'*64)
    if damage == 'user': review[0]['user']['login'] = 'someone-else'
    if damage == 'bot': review[0]['user']['type'] = 'Bot'
    if damage == 'rejected': review[0]['state'] = 'rejected'
    if damage == 'environment': review[0]['environments'] = [{'name':'other'}]
    if damage == 'missing': review = []
    if damage == 'duplicate': review *= 2
    if damage == 'comment': review[0]['comment'] = 'approved_by: norman67cz'
    with pytest.raises(ValueError): owner_pointer(review)


@pytest.mark.parametrize('damage', ['expired-db', 'due-db', 'future-db', 'different-db', 'baseline', 'platform', 'expired-scan'])
def test_freshness_and_same_database_are_required(tmp_path, damage):
    candidate_fixture(tmp_path)
    version = json.loads((tmp_path/'scanner-version.json').read_text())
    execution = json.loads((tmp_path/'scan-execution.json').read_text())
    now = datetime.now(timezone.utc)
    if damage == 'expired-db': version['VulnerabilityDB']['UpdatedAt'] = (now-timedelta(hours=25)).isoformat()
    if damage == 'due-db': version['VulnerabilityDB']['NextUpdate'] = now.isoformat()
    if damage == 'future-db': version['VulnerabilityDB']['UpdatedAt'] = (now+timedelta(hours=1)).isoformat()
    if damage == 'different-db': execution['db_after'] = 'f'*64
    if damage == 'baseline': execution['baseline'] = 'mutable:tag'
    if damage == 'platform': execution['platform'] = 'linux/arm64'
    if damage == 'expired-scan': execution['completed_at'] = (now-timedelta(hours=25)).isoformat()
    with pytest.raises(ValueError): freshness(version, execution, now)


def test_gate_and_publisher_receipt_integrity(tmp_path, monkeypatch):
    for k, v in {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'norman67cz/ultimate-ca-manager',
                 'GITHUB_RUN_ID': '111', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_WORKFLOW_SHA': 'a'*40}.items():
        monkeypatch.setenv(k, v)
    candidate = candidate_fixture(tmp_path)
    seal(tmp_path, ROOT/'frontend/package-lock.json')
    scan_hash = file_hash(tmp_path/'security-evidence.json')
    reviews, raw = review_fixture(candidate, scan_hash)
    # A semantically identical reserialization would still change these bytes.
    raw = json.dumps(json.loads(raw), indent=2).encode() + b'\r\n'
    pointer = owner_pointer(reviews)
    pointer['sha256'] = hashlib.sha256(raw).hexdigest()
    reviews[0]['comment'] = json.dumps(pointer)
    monkeypatch.setattr(risk, 'github_api', lambda path: json.dumps(reviews).encode())
    monkeypatch.setattr(risk, 'fetch_document', lambda pointer, sha: raw)
    assert check(tmp_path, scan_hash, resolve=True)['result'] == 'success'
    receipt_hash = file_hash(tmp_path/'risk-review.json')
    assert check(tmp_path, scan_hash, receipt_hash=receipt_hash)['result'] == 'success'

    publisher = load('build-active24-image.yml')['jobs']['publish']
    upload = next(step['with'] for step in publisher['steps']
                  if step.get('with', {}).get('name', '').startswith('publication-evidence-'))
    prefix = '${{ runner.temp }}/candidate/'
    archive_inputs = {path.removeprefix(prefix) for path in upload['path'].splitlines()}
    assert archive_inputs == {'publication*.json', 'staging-verification.json', 'registry-check.log',
                              'risk-review.json', 'risk-summary.json', DOCUMENT}
    assert int(upload['retention-days']) == 90
    archived_document = tmp_path / next(name for name in archive_inputs if name == DOCUMENT)
    review = json.loads((tmp_path/'risk-review.json').read_text())
    assert archived_document.read_bytes() == raw
    assert file_hash(archived_document) == owner_pointer(review['reviews'])['sha256']

    archived_document.write_bytes(raw + b' ')
    with pytest.raises(ValueError, match='Decision document SHA-256 mismatch'):
        check(tmp_path, scan_hash, receipt_hash=receipt_hash)
    archived_document.write_bytes(raw)
    review['reviews'][0]['user']['login'] = 'forged'
    (tmp_path/'risk-review.json').write_text(json.dumps(review))
    with pytest.raises(ValueError, match='differs'): check(tmp_path, scan_hash, receipt_hash=receipt_hash)


@pytest.mark.parametrize('change', ['none', 'image-name', 'id', 'package', 'version', 'severity', 'fix', 'missing', 'library-path'])
def test_unknown_only_inherits_unchanged_production_evidence(tmp_path, change):
    candidate, key, bundle, scan_hash = setup(tmp_path, 'UNKNOWN')
    current_path = tmp_path / 'image-scan.json'
    current = json.loads(current_path.read_text())
    baseline_path = tmp_path / 'production-scan.json'
    baseline = json.loads(baseline_path.read_text())
    baseline['Results'][0]['Vulnerabilities'] = copy.deepcopy(current['Results'][0]['Vulnerabilities'])
    row = baseline['Results'][0]['Vulnerabilities'][0]
    if change == 'image-name': baseline['Results'][0]['Target'] = 'another-image (debian 13)'
    if change == 'id': row['VulnerabilityID'] = 'CVE-other'
    if change == 'package': row['PkgName'] = 'another-component'
    if change == 'version': row['InstalledVersion'] = 'older'
    if change == 'severity': row['Severity'] = 'LOW'
    if change == 'fix': row['FixedVersion'] = 'new-fix'
    if change == 'missing': baseline['Results'][0]['Vulnerabilities'] = []
    if change == 'library-path':
        current['Results'][0]['Type'] = baseline['Results'][0]['Type'] = 'python-pkg'
        baseline['Results'][0]['Target'] = '/different/library/path'
        current_path.write_text(json.dumps(current))
    baseline_path.write_text(json.dumps(baseline))
    if change in {'none', 'image-name'}:
        result = evaluate(tmp_path, candidate, bundle, scan_hash)
        assert result['external_findings'][0]['severity'] == 'UNKNOWN'
        assert result['new_or_uncomparable'] == 0 and result['acceptances'] == 0
    else:
        with pytest.raises(ValueError, match='lack individual'):
            evaluate(tmp_path, candidate, bundle, scan_hash)


@pytest.mark.parametrize('damage', [None, 'exploitable', 'unknown', 'not-reviewed', 'expired'])
def test_new_unknown_needs_individual_supported_owner_assessment(tmp_path, damage):
    candidate, key, bundle, scan_hash = setup(tmp_path, 'UNKNOWN', frontend=True)
    with pytest.raises(ValueError, match='lack individual'):
        evaluate(tmp_path, candidate, bundle, scan_hash)
    record = decision(key, 'UNKNOWN', kind='assessment')
    if damage in {'exploitable', 'unknown'}: record['exposure'] = damage
    if damage == 'not-reviewed': record['new_finding_reviewed'] = False
    if damage == 'expired': record['expires_at'] = '2000-01-01T00:00:00Z'
    bundle['decisions'] = [record]
    if damage:
        with pytest.raises(ValueError): evaluate(tmp_path, candidate, bundle, scan_hash)
    else:
        assert evaluate(tmp_path, candidate, bundle, scan_hash)['acceptances'] == 0


def test_known_exploitation_overrides_inherited_unknown(tmp_path):
    candidate, key, bundle, scan_hash = setup(tmp_path, 'UNKNOWN')
    baseline = json.loads((tmp_path / 'production-scan.json').read_text())
    baseline['Results'][0]['Vulnerabilities'] = json.loads((tmp_path / 'image-scan.json').read_text())['Results'][0]['Vulnerabilities']
    (tmp_path / 'production-scan.json').write_text(json.dumps(baseline))
    record = decision(key, 'UNKNOWN', kind='assessment'); record['exposure'] = 'exploitable'
    bundle['decisions'] = [record]
    with pytest.raises(ValueError, match='R01/R02'): evaluate(tmp_path, candidate, bundle, scan_hash)


def test_newly_disclosed_unknown_in_both_images_still_needs_owner_assessment(tmp_path):
    candidate, key, bundle, scan_hash = setup(tmp_path, 'UNKNOWN')
    for name in ['image-scan.json', 'production-scan.json']:
        data = json.loads((tmp_path/name).read_text())
        data['Results'][0]['Vulnerabilities'] = [{'VulnerabilityID':'CVE-newly-disclosed',
            'PkgName':'fixture', 'InstalledVersion':'1.0', 'Severity':'UNKNOWN'}]
        (tmp_path/name).write_text(json.dumps(data))
    with pytest.raises(ValueError, match='lack individual'):
        evaluate(tmp_path, candidate, bundle, scan_hash)
    key[3] = 'CVE-newly-disclosed'
    bundle['decisions'] = [decision(key, 'UNKNOWN', kind='assessment')]
    assert evaluate(tmp_path, candidate, bundle, scan_hash)['new_or_uncomparable'] == 1
