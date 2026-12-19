"""Authenticated approval pointers and immutable GitHub decision artifacts."""
import hashlib
import io
import json
import re
import subprocess
from datetime import datetime, timezone
from zipfile import BadZipFile, ZipFile

from active24_ci import REPOSITORY

REPOSITORY_ID = 1308856389
OWNER = 'norman67cz'
OWNER_ID = 76921035
ENVIRONMENT = 'active24-production'
ENVIRONMENT_ID = 31022146118
INTAKE_PATH = '.github/workflows/active24-decision.yml'
INTAKE_REF = 'main'
INTAKE_EVENT = 'workflow_dispatch'
DOCUMENT = 'release-decisions.json'
ARTIFACT = 'active24-release-decisions'
MAX_DOCUMENT = 65_000
MAX_ZIP = 131_072
HASH = re.compile(r'[0-9a-f]{64}')
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError('Invalid approval JSON') from None


def owner_pointer(reviews):
    relevant = [row for row in reviews
                if any(env.get('name') == ENVIRONMENT for env in row.get('environments', []))]
    if len(relevant) != 1:
        raise ValueError('Exactly one protected owner approval is required')
    row = relevant[0]
    user = row.get('user', {})
    if (row.get('state') != 'approved' or user.get('login') != OWNER
            or user.get('id') != OWNER_ID or user.get('type') != 'User'
            or [(env.get('name'), env.get('id')) for env in row['environments']]
            != [(ENVIRONMENT, ENVIRONMENT_ID)]):
        raise ValueError('Protected approval identity mismatch')
    comment = row.get('comment')
    if not isinstance(comment, str) or not comment.isascii() or len(comment) >= 1000:
        raise ValueError('Invalid approval pointer length or encoding')
    ref = decode(comment)
    if (not isinstance(ref, dict) or set(ref) != {'schema', 'artifact_id', 'artifact_run_id', 'sha256'}
            or type(ref['schema']) is not int or ref['schema'] != 1
            or any(type(ref[k]) is not int or not 1 <= ref[k] < 2**63
                   for k in ('artifact_id', 'artifact_run_id'))
            or not isinstance(ref['sha256'], str) or not HASH.fullmatch(ref['sha256'])):
        raise ValueError('Invalid approval pointer fields')
    return ref


def _fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) <= set(required) | set(optional):
        raise ValueError('Unexpected public decision document fields')


def public_document(raw):
    """Allow only structured decisions with opaque evidence references."""
    if not 0 < len(raw) <= MAX_DOCUMENT:
        raise ValueError('Decision document size is out of bounds')
    bundle = decode(raw)
    _fields(bundle, ('schema', 'context', 'image_digest', 'scan_sha256', 'source_review', 'decisions'))
    ctx = bundle['context']
    _fields(ctx, ('repository', 'sha', 'run_id', 'run_attempt', 'workflow_sha'))
    source = bundle['source_review']
    _fields(source, ('sha', 'upstream_high_critical_analyzed', 'active24_proven_high_critical_fixed',
                     'no_unresolved_exploitable_findings', 'evidence_reference', 'evidence_sha256'))
    if (type(bundle['schema']) is not int or bundle['schema'] != 1 or ctx['repository'] != REPOSITORY
            or ctx['run_attempt'] != '1' or not re.fullmatch(r'[1-9][0-9]{0,18}', ctx['run_id'])
            or any(not re.fullmatch(r'[0-9a-f]{40}', value)
                   for value in (ctx['sha'], ctx['workflow_sha'], source['sha']))
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', bundle['image_digest'])
            or not HASH.fullmatch(bundle['scan_sha256']) or not HASH.fullmatch(source['evidence_sha256'])
            or not IDENTIFIER.fullmatch(source['evidence_reference'])
            or any(type(source[k]) is not bool for k in ('upstream_high_critical_analyzed',
                   'active24_proven_high_critical_fixed', 'no_unresolved_exploitable_findings'))
            or not isinstance(bundle['decisions'], list)):
        raise ValueError('Invalid public decision document metadata')
    for row in bundle['decisions']:
        _fields(row, ('finding', 'severity', 'fixed_version', 'scope', 'kind', 'exposure', 'evidence',
                      'assessed_at', 'expires_at'),
                ('new_finding_reviewed', 'supported_fix', 'correction_reason'))
        evidence = row['evidence']
        _fields(evidence, ('reference', 'sha256'))
        finding = row['finding']
        if (not IDENTIFIER.fullmatch(evidence['reference']) or not HASH.fullmatch(evidence['sha256'])
                or not isinstance(finding, list) or len(finding) != 6
                or finding[0] not in {'image-scan.json', 'frontend-scan.json'}
                or finding[1] not in {'debian', 'python-pkg', 'npm'}
                or any(not re.fullmatch(r'[A-Za-z0-9._:/@+%~!(), -]{1,256}', value) for value in finding[2:])
                or not re.fullmatch(r'[A-Za-z0-9._:+~,! -]{0,128}', row['fixed_version'])
                or row['severity'] not in {'LOW', 'MEDIUM', 'HIGH', 'CRITICAL', 'UNKNOWN'}
                or row['scope'] != 'public-image' or row['kind'] not in {'acceptance', 'assessment', 'correction'}
                or row['exposure'] not in {'low', 'not_applicable', 'exploitable', 'unknown'}
                or type(row.get('new_finding_reviewed', False)) is not bool
                or row.get('supported_fix', 'none') != 'none'
                or row.get('correction_reason', 'proven_fixed') not in
                    {'component_absent', 'proven_fixed', 'scanner_misidentification'}):
            raise ValueError('Invalid public decision record')
        for field in ('assessed_at', 'expires_at'):
            if not re.fullmatch(r'[0-9T:Z.+-]{20,35}', row[field]):
                raise ValueError('Invalid public decision timestamp')
    return bundle


def read_document(raw, expected):
    if not HASH.fullmatch(expected) or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Decision document SHA-256 mismatch')
    return public_document(raw)


def github_api(path):
    try:
        return subprocess.run(['gh', 'api', '--hostname', 'github.com', f'repos/{REPOSITORY}/{path}'],
                              capture_output=True, check=True, timeout=30).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError('GitHub approval or artifact evidence unavailable') from None


def fetch_document(ref, source_sha, api=github_api):
    run_id, artifact_id = ref['artifact_run_id'], ref['artifact_id']
    run = decode(api(f'actions/runs/{run_id}'))
    workflow_id = run.get('workflow_id')
    if type(workflow_id) is not int or workflow_id <= 0:
        raise ValueError('Missing intake workflow identity')
    workflow = decode(api(f'actions/workflows/{workflow_id}'))
    if (workflow.get('path') != INTAKE_PATH or workflow.get('state') != 'active'
            or type(workflow.get('id')) is not int or run.get('workflow_id') != workflow['id']
            or run.get('path') != INTAKE_PATH or run.get('id') != run_id
            or run.get('head_branch') != INTAKE_REF or run.get('event') != INTAKE_EVENT
            or run.get('status') != 'completed' or run.get('conclusion') != 'success'
            or run.get('run_attempt') != 1 or run.get('head_sha') != source_sha
            or any(run.get(key, {}).get('id') != REPOSITORY_ID
                   or run[key].get('full_name') != REPOSITORY for key in ('repository', 'head_repository'))
            or any(run.get(key, {}).get('id') != OWNER_ID
                   or run[key].get('login') != OWNER for key in ('actor', 'triggering_actor'))):
        raise ValueError('Untrusted decision intake workflow run')
    path = f'actions/artifacts/{artifact_id}'
    artifact = decode(api(path))
    origin = artifact.get('workflow_run') or {}
    digest = artifact.get('digest') or ''
    size = artifact.get('size_in_bytes')
    expiry = datetime.fromisoformat(artifact.get('expires_at', '').replace('Z', '+00:00'))
    if (artifact.get('id') != artifact_id or artifact.get('name') != ARTIFACT
            or artifact.get('expired') is not False or expiry <= datetime.now(timezone.utc)
            or type(size) is not int or not 0 < size <= MAX_ZIP
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest)
            or origin.get('id') != run_id or origin.get('head_sha') != source_sha
            or origin.get('head_branch') != INTAKE_REF
            or any(origin.get(key) != REPOSITORY_ID for key in ('repository_id', 'head_repository_id'))):
        raise ValueError('Missing, expired or foreign decision artifact')
    archive = api(path + '/zip')
    if len(archive) != size or hashlib.sha256(archive).hexdigest() != digest[7:]:
        raise ValueError('Decision ZIP SHA-256 or size mismatch')
    try:
        with ZipFile(io.BytesIO(archive)) as zipped:
            entries = zipped.infolist()
            mode = (entries[0].external_attr >> 16) & 0o170000 if len(entries) == 1 else None
            if (len(entries) != 1 or entries[0].filename != DOCUMENT
                    or not 0 < entries[0].file_size <= MAX_DOCUMENT
                    or entries[0].flag_bits & 1 or mode not in (0, 0o100000)):
                raise ValueError('Unexpected decision ZIP contents')
            raw = zipped.read(entries[0])
    except (BadZipFile, RuntimeError, NotImplementedError):
        raise ValueError('Invalid decision ZIP archive') from None
    read_document(raw, ref['sha256'])
    return raw
