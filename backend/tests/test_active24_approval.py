"""The short approval authenticates exactly one immutable public document."""
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from zipfile import ZipFile

import pytest

from tests.test_active24_risk import decision, setup
import active24_approval as transport
from active24_risk import evaluate

SHA = 'a' * 40


def encode(obj):
    return json.dumps(obj, separators=(',', ':')).encode()


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    for k, v in {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': transport.REPOSITORY,
                 'GITHUB_RUN_ID': '111', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_WORKFLOW_SHA': SHA}.items():
        monkeypatch.setenv(k, v)
    candidate, finding, bundle, scan_hash = setup(tmp_path)
    bundle['decisions'] = [decision(finding)]
    repo = {'id': transport.REPOSITORY_ID, 'full_name': transport.REPOSITORY}
    owner = {'id': transport.OWNER_ID, 'login': transport.OWNER, 'type': 'User'}
    workflow = {'id': 42, 'path': transport.INTAKE_PATH, 'state': 'active'}
    run = dict(id=45, workflow_id=42, path=transport.INTAKE_PATH, head_branch='main', event='workflow_dispatch',
               status='completed', conclusion='success', run_attempt=1, head_sha=SHA, repository=repo,
               head_repository=dict(repo), actor=owner, triggering_actor=dict(owner))
    meta = dict(id=46, name=transport.ARTIFACT, expired=False,
                expires_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
                workflow_run=dict(id=45, head_sha=SHA, head_branch='main',
                                  repository_id=transport.REPOSITORY_ID, head_repository_id=transport.REPOSITORY_ID))
    ref = {'schema': 1, 'artifact_id': 46, 'artifact_run_id': 45, 'sha256': ''}
    reviews = [dict(state='approved', user=dict(owner), environments=[
        {'name': transport.ENVIRONMENT, 'id': transport.ENVIRONMENT_ID}])]
    return candidate, bundle, scan_hash, workflow, run, meta, ref, reviews


def resolve(artifact, *, raw=None, entry=transport.DOCUMENT, extra=False, wrong_hash=False, unavailable=False):
    candidate, bundle, _, workflow, run, meta, ref, reviews = artifact
    raw = raw if raw is not None else encode(bundle)
    ref['sha256'] = '0'*64 if wrong_hash else hashlib.sha256(raw).hexdigest()
    reviews[0]['comment'] = encode(ref).decode()
    pointer = transport.owner_pointer(reviews)
    data = io.BytesIO()
    with ZipFile(data, 'w') as archive:
        archive.writestr(entry, raw)
        if extra:
            archive.writestr('extra.json', '{}')
    zipped = data.getvalue()
    meta.setdefault('size_in_bytes', len(zipped))
    meta.setdefault('digest', 'sha256:'+hashlib.sha256(zipped).hexdigest())
    responses = {'actions/workflows/42': encode(workflow),
                 'actions/runs/45': encode(run), 'actions/artifacts/46/zip': zipped}
    if not unavailable:
        responses['actions/artifacts/46'] = encode(meta)

    def api(path):
        if path not in responses:
            raise ValueError('GitHub artifact evidence unavailable')
        return responses[path]

    return transport.fetch_document(pointer, candidate['sha'], api=api)


def test_complete_owner_approval(tmp_path, artifact):
    raw = resolve(artifact)
    candidate, _, scan_hash, *rest = artifact
    assert evaluate(tmp_path, candidate, transport.public_document(raw), scan_hash)['acceptances'] == 1


@pytest.mark.parametrize('change', ['workflow', 'repo', 'head-repo', 'run', 'attempt', 'source',
    'foreign-artifact', 'expired', 'expiry-date', 'missing', 'owner', 'env-id',
    'zip-hash', 'doc-hash', 'zip-extra', 'zip-path', 'invalid-json', 'duplicate-field'])
def test_transport_rejects_bad_evidence(artifact, change):
    _, _, _, wf, run, meta, _, review = artifact
    options = {}
    if change == 'workflow': wf['path'] = 'different.yml'
    if change == 'repo': run['repository']['id'] = 1
    if change == 'head-repo': run['head_repository']['id'] = 1
    if change == 'run': run['id'] = 1
    if change == 'attempt': run['run_attempt'] = 2
    if change == 'source': run['head_sha'] = '1'*40
    if change == 'foreign-artifact': meta['workflow_run']['id'] = 1
    if change == 'expired': meta['expired'] = True
    if change == 'expiry-date': meta['expires_at'] = '2020-01-01T00:00:00Z'
    if change == 'missing': options['unavailable'] = True
    if change == 'owner': review[0]['user']['id'] = 1
    if change == 'env-id': review[0]['environments'][0]['id'] = 1
    if change == 'zip-hash': meta['digest'] = 'sha256:'+'1'*64
    if change == 'doc-hash': options['wrong_hash'] = True
    if change == 'zip-extra': options['extra'] = True
    if change == 'zip-path': options['entry'] = '../release-decisions.json'
    if change == 'invalid-json': options['raw'] = b'{"'
    if change == 'duplicate-field': options['raw'] = b'{"schema":1,"schema":1}'
    with pytest.raises(ValueError):
        resolve(artifact, **options)


@pytest.mark.parametrize('change', ['release-run', 'release-attempt', 'image', 'scanner', 'expired-decision'])
def test_transport_still_requires_release_policy(tmp_path, artifact, monkeypatch, change):
    candidate, bundle, scan_hash, *rest = artifact
    if change == 'release-run': monkeypatch.setenv('GITHUB_RUN_ID', '222')
    if change == 'release-attempt': monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '2')
    if change == 'image': bundle['image_digest'] = 'sha256:'+'1'*64
    if change == 'scanner': bundle['scan_sha256'] = '1'*64
    now = datetime.now(timezone.utc)
    if change == 'expired-decision':
        bundle['decisions'][0]['expires_at'] = (now-timedelta(seconds=1)).isoformat()
    raw = resolve(artifact)
    with pytest.raises(ValueError):
        evaluate(tmp_path, candidate, transport.public_document(raw), scan_hash, now=now)


def test_many_decisions_and_maximum_pointer_ids(artifact):
    _, bundle, _, _, _, _, _, reviews = artifact
    bundle['decisions'] = [dict(bundle['decisions'][0], finding=[
        'image-scan.json', 'debian', 'fixture', f'CVE-2026-{i:05}', 'fixture', '1.0'])
        for i in range(100)]
    raw = resolve(artifact)
    assert len(raw) > 1024 and len(transport.public_document(raw)['decisions']) == 100
    pointer = {'schema': 1, 'artifact_id': 2**63-1, 'artifact_run_id': 2**63-1,
               'sha256': hashlib.sha256(raw).hexdigest()}
    reviews[0]['comment'] = encode(pointer).decode()
    assert len(reviews[0]['comment']) < 200 and transport.owner_pointer(reviews) == pointer
