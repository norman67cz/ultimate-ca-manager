"""Scanner evidence is not trusted merely because the scanner exited zero."""
from datetime import datetime, timedelta, timezone
import copy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/ci'))
from active24_ci import execution_context, file_hash
from active24_scan import seal, verify

ROOT = Path(__file__).resolve().parents[2]


def write_scan_fixture(out, candidate):
    now = datetime.now(timezone.utc)
    version = {'Version': '0.70.0', 'VulnerabilityDB': {'Version': 2,
        'UpdatedAt': (now - timedelta(hours=2)).isoformat(), 'NextUpdate': (now + timedelta(hours=10)).isoformat(),
        'DownloadedAt': (now - timedelta(hours=1)).isoformat()}}
    (out / 'scanner-version.json').write_text(json.dumps(version))
    for name in ['image', 'frontend']:
        report = {'SchemaVersion': 2, 'Trivy': {'Version': '0.70.0'},
            'ArtifactName': candidate['image_id'] if name == 'image' else 'frontend/package-lock.json',
            'ArtifactType': 'container_image' if name == 'image' else 'filesystem',
            'Metadata': {'ImageID': candidate['image_id']},
            'Results': [{'Type': k, 'Class': 'os-pkgs' if k == 'debian' else 'lang-pkgs',
                         'Target': 'fixture', 'Packages': [{'Name': 'fixture', 'Version': '1.0'}],
                         'Vulnerabilities': []} for k in (['debian', 'python-pkg'] if name == 'image' else ['npm'])]}
        (out / (name + '-scan.json')).write_text(json.dumps(report))
        (out / (name + '-sbom.cdx.json')).write_text(json.dumps({'bomFormat': 'CycloneDX', 'components': [{'name': 'fixture'}],
            'metadata': {'component': {'name': report['ArtifactName']}}}))

    from active24_risk import BASELINE
    production = json.loads((out / 'image-scan.json').read_text())
    production.update(ArtifactName=BASELINE, Metadata={'RepoDigests': [BASELINE],
                      'ImageConfig': {'architecture': 'amd64', 'os': 'linux'}})
    (out / 'production-scan.json').write_text(json.dumps(production))
    (out / 'scan-execution.json').write_text(json.dumps(dict(baseline=BASELINE, platform='linux/amd64',
        db_before='d'*64, db_after='d'*64, started_at=(now-timedelta(minutes=2)).isoformat(),
        completed_at=(now-timedelta(minutes=1)).isoformat())))


def candidate_fixture(out):
    candidate = {'sha': 'a' * 40, 'image_id': 'sha256:' + 'b' * 64, 'archive_sha256': 'c' * 64,
                 'context': execution_context('a' * 40), 'oci': {'root_digest': 'sha256:' + 'b'*64},
                 'inputs': {'frontend/package-lock.json': file_hash(ROOT / 'frontend/package-lock.json')}}
    (out / 'candidate.json').write_text(json.dumps(candidate))
    write_scan_fixture(out, candidate)
    return candidate


def test_complete_evidence_roundtrip(tmp_path):
    candidate = candidate_fixture(tmp_path)
    seal(tmp_path, ROOT / 'frontend/package-lock.json')
    verify(tmp_path, candidate, file_hash(tmp_path / 'security-evidence.json'))


@pytest.mark.parametrize('filename,field,value', [
    ('image-scan.json', 'ArtifactName', 'other-image'),
    ('image-scan.json', 'Metadata', {'ImageID': 'sha256:' + 'e' * 64}),
    ('image-scan.json', 'Results', [{'Type': 'debian'}]),
    ('image-scan.json', 'Trivy', {'Version': 'different'}),
    ('frontend-scan.json', 'ArtifactName', 'other-lock.json'),
    ('frontend-scan.json', 'Results', []),
    ('image-scan.json', 'Results', [{'Type': 'debian'}, {'Type': 'python-pkg'}]),
    ('scanner-version.json', 'VulnerabilityDB', {}),
    ('scanner-version.json', 'VulnerabilityDB', {'Version': 2, 'UpdatedAt': 'invalid'}),
    ('image-sbom.cdx.json', 'components', []),
    ('image-sbom.cdx.json', 'metadata', {'component': {'name': 'other-image'}}),
])
def test_wrong_or_incomplete_scanner_output_cannot_be_sealed(tmp_path, filename, field, value):
    candidate_fixture(tmp_path)
    report = json.loads((tmp_path / filename).read_text()); report[field] = value
    (tmp_path / filename).write_text(json.dumps(report))
    with pytest.raises(ValueError):
        seal(tmp_path, ROOT / 'frontend/package-lock.json')


@pytest.mark.parametrize('damage', ['report', 'candidate', 'context', 'hash', 'lockfile'])
def test_evidence_substitution_after_scanning_is_rejected(tmp_path, damage):
    candidate = candidate_fixture(tmp_path)
    seal(tmp_path, ROOT / 'frontend/package-lock.json')
    expected = file_hash(tmp_path / 'security-evidence.json')
    candidate = copy.deepcopy(candidate)
    if damage == 'report': (tmp_path / 'image-scan.json').write_text('{}')
    elif damage == 'candidate': (tmp_path / 'candidate.json').write_text('{}')
    elif damage == 'context': candidate['sha'] = 'f' * 40
    elif damage == 'hash': expected = '0' * 64
    else: candidate['inputs']['frontend/package-lock.json'] = '0' * 64
    with pytest.raises(ValueError):
        verify(tmp_path, candidate, expected)


@pytest.mark.parametrize('vulnerability', [{'VulnerabilityID': 'CVE-fixture'}, {'Severity': 'UNKNOWN'},
                                        {'VulnerabilityID': 'CVE-fixture', 'Severity': 'misspelled'},
                                        {'VulnerabilityID': 'CVE-fixture', 'Severity': 'HIGH'}])
def test_malformed_or_blocking_vulnerability_fails_closed(tmp_path, vulnerability):
    candidate_fixture(tmp_path)
    path = tmp_path / 'frontend-scan.json'
    data = json.loads(path.read_text()); data['Results'][0]['Vulnerabilities'] = [vulnerability]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError): seal(tmp_path, ROOT / 'frontend/package-lock.json')
