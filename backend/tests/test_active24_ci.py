"""Fork policy and release evidence: adverse inputs must fail closed."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from tests.workflow_support import evaluate, load, triggers
from tests.test_active24_oci import fixture_archive, archive_identity

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('active24_ci', ROOT / 'scripts/ci/active24_ci.py')
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
SHA = 'a' * 40
IMAGE = 'sha256:' + 'b' * 64
APPLICATION_VERSION = (ROOT / 'VERSION').read_text().strip()
CURRENT_RELEASE_REF = 'refs/tags/active24-v' + '.'.join(APPLICATION_VERSION.split('.')[:2]) + '.4'


@pytest.mark.parametrize('path,level', [
    ('docs/ACTIVE24_CI.md', 'L3'), ('CHANGELOG.md', 'L3'),
    ('README.md', 'L3'), ('docs/LOG_ROTATION.md', 'L3'),
    ('docs/testing/test.sh', 'L3'), ('SECURITY.md', 'L3'),
    ('frontend/src/components/Button.jsx', 'L2'),
    ('frontend/src/services/webauthn.service.js', 'L3'),
    ('frontend/src/pages/LoginPage.jsx', 'L3'), ('backend/auth/token.py', 'L3'),
    ('backend/api/v2/roles.py', 'L3'), ('backend/services/ca_service.py', 'L3'),
    ('backend/migrations/new.py', 'L3'), ('backend/requirements.txt', 'L3'),
    ('frontend/package-lock.json', 'L3'), ('Dockerfile', 'L3'),
    ('.github/workflows/tests.yml', 'L3'), ('scripts/ci/build-active24.sh', 'L3'),
    ('unknown/new.file', 'L3'), ('docs/SECURITY.md', 'L3'),
])
def test_classification(path, level):
    assert ci.classify([path]) == level
    assert ci.classify(['docs/guide.md', path]) == level


def test_upstream_manual_empty_and_mixed_changes_are_conservative():
    assert ci.classify([]) == 'L3'
    assert ci.classify(['docs/guide.md'], branch='upgrade/upstream') == 'L3'
    assert ci.classify(['docs/guide.md'], full=True) == 'L3'
    assert ci.classify(['docs/a.md', 'Dockerfile']) == 'L3'


def results(level):
    required = ci.COMMON | (ci.STANDARD if level != 'L1' else set()) | (ci.REGRESSION if level == 'L3' else set())
    return {k: {'result': 'success' if k in required else 'skipped'} for k in ci.COMMON | ci.STANDARD | ci.REGRESSION}


@pytest.mark.parametrize('level', ['L1', 'L2', 'L3'])
def test_valid_profile(level):
    assert ci.validation_gate(level, SHA, SHA, results(level))['result'] == 'success'


@pytest.mark.parametrize('job', sorted(ci.COMMON | ci.STANDARD | ci.REGRESSION))
@pytest.mark.parametrize('bad', ['failure', 'cancelled', 'skipped', '', None])
def test_every_missing_or_unsuccessful_full_requirement_blocks(job, bad):
    state = results('L3')
    if bad is None:
        state.pop(job)
    else:
        state[job]['result'] = bad
    with pytest.raises(ValueError):
        ci.validation_gate('L3', SHA, SHA, state)


def release_results():
    return {k: {'result': 'success', 'outputs': {'context': json.dumps(ci.execution_context(SHA)), 'scan_sha': 'd' * 64, 'validation_sha': 'e' * 64}}
            for k in ['policy', 'regression', 'candidate', 'smoke']}


@pytest.mark.parametrize('scan_sha', ['', None, 'wrong', 'a' * 63, 'A' * 64])
def test_missing_or_malformed_scan_digest_blocks_release_gate(scan_sha):
    state = release_results()
    if scan_sha is None:
        state['candidate']['outputs'].pop('scan_sha')
    else:
        state['candidate']['outputs']['scan_sha'] = scan_sha
    with pytest.raises((ValueError, TypeError)):
        ci.release_gate(SHA, state, SHA, 'L3', SHA, IMAGE, IMAGE)


@pytest.mark.parametrize('job', ['policy', 'regression', 'candidate', 'smoke'])
@pytest.mark.parametrize('bad', ['failure', 'cancelled', 'skipped', None])
def test_release_prerequisite_failure_blocks(job, bad):
    state = release_results()
    if bad is None:
        del state[job]
    else:
        state[job] = bad
    with pytest.raises(ValueError):
        ci.release_gate(SHA, state, SHA, 'L3', SHA, IMAGE, IMAGE)


@pytest.mark.parametrize('regression_sha,level,smoke_sha,smoke_image', [
    ('c' * 40, 'L3', SHA, IMAGE), (SHA, 'L2', SHA, IMAGE),
    (SHA, 'L3', 'c' * 40, IMAGE), (SHA, 'L3', SHA, 'sha256:' + 'c' * 64),
    ('', '', '', ''),
])
def test_release_evidence_identity(regression_sha, level, smoke_sha, smoke_image):
    state = release_results()
    with pytest.raises(ValueError):
        ci.release_gate(SHA, state, regression_sha, level, smoke_sha, smoke_image, IMAGE)


def test_release_success_and_checkout_mismatch():
    state = release_results()
    assert ci.release_gate(SHA, state, SHA, 'L3', SHA, IMAGE, IMAGE)['image_id'] == IMAGE
    with pytest.raises(ValueError):
        ci.validation_gate('L3', SHA, 'c' * 40, results('L3'))


@pytest.mark.parametrize('repository,event,ref,main', [
    ('attacker/fork', 'push', 'refs/tags/active24-v3.8.4', SHA),
    (ci.REPOSITORY, 'pull_request', 'refs/tags/active24-v3.8.4', SHA),
    (ci.REPOSITORY, 'pull_request_target', 'refs/tags/active24-v3.8.4', SHA),
    (ci.REPOSITORY, 'workflow_dispatch', 'refs/heads/main', SHA),
    (ci.REPOSITORY, 'push', 'refs/tags/v3.8.4', SHA),
    (ci.REPOSITORY, 'push', 'refs/tags/active24-v3.8.4;echo x', SHA),
    (ci.REPOSITORY, 'push', 'refs/tags/active24-v3.8.4', 'c' * 40),
])
def test_unauthorized_publication(repository, event, ref, main):
    with pytest.raises(ValueError):
        ci.publication_policy(repository, event, ref, SHA, main, True)


def test_publication_requires_tag_and_rehearsal_never_publishes():
    assert ci.publication_policy(ci.REPOSITORY, 'push', 'refs/tags/active24-v3.8.4', SHA, SHA, True)
    assert not ci.publication_policy(ci.REPOSITORY, 'workflow_dispatch', 'refs/heads/feature/x', SHA, SHA, False)


def test_fork_patch_version_preserves_the_application_release_line():
    ci.release_version_matches('active24-v3.8.4', '3.8\n')
    ci.release_version_matches('active24-v2.245.1', '2.245')
    with pytest.raises(ValueError):
        ci.release_version_matches('active24-v4.0.0', '3.8')


def test_publisher_without_explicit_approval_exits_before_docker():
    import os
    process = subprocess.run(['bash', str(ROOT / 'scripts/ci/publish-active24.sh'), '/does/not/exist',
                              SHA, 'active24-v3.8.4'], capture_output=True, text=True,
                             env={**os.environ, 'UCM_PUBLISH_APPROVED': 'false'})
    assert process.returncode == 2 and 'Publication not approved' in process.stderr


@pytest.mark.parametrize('requested,enabled,ref,expected', [
    ('false', '', 'refs/heads/feature/rehearsal', 0),
    ('true', '', CURRENT_RELEASE_REF, 1),
    ('true', 'true', 'refs/heads/main', 1),
    ('true', 'true', CURRENT_RELEASE_REF, 0),
    ('true', 'true', 'refs/tags/active24-v0.0.4', 1),
])
def test_actual_workflow_policy_step_and_output_protocol(tmp_path, requested, enabled, ref, expected):
    import os
    step = next(s for s in load('build-active24-image.yml')['jobs']['policy']['steps'] if s.get('id') == 'policy')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    fake_git = bin_dir / 'git'
    fake_git.write_text(f'#!/bin/sh\nprintf "{SHA}\\trefs/heads/main\\n"\n')
    fake_git.chmod(0o755)
    output = tmp_path / 'output'
    env = {**os.environ, 'PATH': f'{bin_dir}:' + os.environ['PATH'], 'RUNNER_TEMP': str(tmp_path),
           'GITHUB_OUTPUT': str(output), 'REPOSITORY': ci.REPOSITORY, 'EVENT': 'workflow_dispatch',
           'SOURCE_SHA': SHA, 'REF': ref, 'REQUEST_PUBLISH': requested, 'PUBLICATION_ENABLED': enabled,
           'GITHUB_RUN_ATTEMPT': '1'}
    proc = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', step['run']], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    assert (proc.returncode == 0) == (expected == 0), proc.stderr
    if expected == 0:
        outputs = dict(line.split('=', 1) for line in output.read_text().splitlines())
        assert outputs == {'publish': requested, 'application_version': APPLICATION_VERSION,
                           'version': ref.removeprefix('refs/tags/') if requested == 'true' else 'sha-' + SHA[:12]}


def test_archive_tampering_and_build_identity(tmp_path):
    loaded = fixture_archive(tmp_path)
    image_id = loaded['Id']
    archive = ci.file_hash(tmp_path / 'image.tar')
    data = dict(schema=2, sha=SHA, image_id=image_id, archive_sha256=archive,
                oci=archive_identity(tmp_path / 'image.tar'), context=ci.execution_context(SHA))
    (tmp_path / 'candidate.json').write_text(json.dumps(data))
    assert ci.verify_artifact(tmp_path, SHA, image_id, archive) == data
    with pytest.raises(ValueError):
        ci.verify_artifact(tmp_path, SHA, 'sha256:' + 'c' * 64, archive)
    with pytest.raises(ValueError):
        ci.verify_artifact(tmp_path, 'c' * 40, IMAGE, archive)
    (tmp_path / 'image.tar').write_bytes(b'changed')
    with pytest.raises(ValueError):
        ci.verify_artifact(tmp_path, SHA, IMAGE, archive)


def test_published_single_manifest_and_attested_oci_index():
    config = {'config': {'digest': IMAGE}}
    ci.verify_registry_manifest(config, IMAGE, lambda _: pytest.fail('unexpected child lookup'))
    child = 'sha256:' + 'c' * 64
    index = {'manifests': [
        {'platform': {'os': 'linux', 'architecture': 'amd64'}, 'digest': child},
        {'platform': {'os': 'unknown', 'architecture': 'unknown'}, 'digest': 'sha256:' + 'd' * 64},
    ]}
    def resolve(digest):
        assert digest == child
        return config
    ci.verify_registry_manifest(index, IMAGE, resolve)
    with pytest.raises(ValueError):
        ci.verify_registry_manifest(config, 'sha256:' + 'e' * 64, resolve)
    index['manifests'].append(index['manifests'][0])
    with pytest.raises(ValueError):
        ci.verify_registry_manifest(index, IMAGE, resolve)


def test_attribution_escapes_plus_and_bot_brackets_and_fails_on_missing_git(monkeypatch):
    for email in ['198982749+github-actions[bot]@users.noreply.github.com',
                  '223556219+Copilot@users.noreply.github.com']:
        def fake_git(*args):
            return SHA if args[0] == 'rev-list' else f'Co-authored-by: Agent <{email}>'
        monkeypatch.setattr(ci, 'git', fake_git)
        with pytest.raises(ValueError, match='bot attribution'):
            ci.check_attribution(SHA, 'b' * 40)
    def missing(*args):
        raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(ci, 'git', missing)
    with pytest.raises(subprocess.CalledProcessError):
        ci.check_attribution(SHA, 'b' * 40)


def test_docs_links_and_fences(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, 'ROOT', tmp_path)
    (tmp_path / 'good.md').write_text('[local](target.md)\n')
    with pytest.raises(ValueError):
        ci.check_docs(['good.md'])
    (tmp_path / 'target.md').write_text('ok\n')
    ci.check_docs(['good.md'])
    (tmp_path / 'good.md').write_text('```bash\necho unfinished\n')
    with pytest.raises(ValueError):
        ci.check_docs(['good.md'])


def test_required_gate_covers_every_job_and_no_docs_path_filter():
    workflow = load('active24-tests.yml')
    assert set(workflow['jobs']['required']['needs']) == ci.COMMON | ci.STANDARD | ci.REGRESSION
    assert workflow['jobs']['required']['if'] == 'always()'
    assert workflow['jobs']['required']['name'] == 'ACTIVE24 / required'
    assert 'paths' not in triggers(workflow)['pull_request']
    assert 'push' not in triggers(workflow)
    for name in ci.STANDARD | ci.REGRESSION:
        job = workflow['jobs'][name]
        for level in ['L1', 'L2', 'L3']:
            expected = level == 'L3' or (level == 'L2' and name in ci.STANDARD)
            assert bool(evaluate(job['if'], {'needs': {'scope': {'outputs': {'level': level}}}})) == expected


def test_no_validation_write_token_or_unpinned_action():
    release = load('build-active24-image.yml')
    assert release['permissions'] == {'contents': 'read'}
    for name, job in release['jobs'].items():
        assert job.get('permissions', {}).get('packages') != 'write'
    assert not {'pull_request', 'pull_request_target'} & set(triggers(release))
    pub = release['jobs']['publish']
    assert set(pub['needs']) == {'policy', 'regression', 'candidate', 'smoke', 'gate'}
    assert 'cancelled()' in pub['if'] and 'ACTIVE24_PUBLICATION_ENABLED' in pub['if']
    assert all('buildx build' not in s.get('run', '') for s in pub['steps'])


@pytest.mark.parametrize('case,allowed', [('valid', True), ('dirty', False), ('rehearsal', False),
    ('missing-gate', False), ('wrong-smoke', False), ('wrong-loaded-image', False),
    ('wrong-run', False), ('wrong-attempt', False), ('wrong-policy', False), ('moved-tag', False),
    ('wrong-staging', False), ('staging-failure', False), ('production-failure', False), ('wrong-production', False), ('tampered-scan', False),
    ('existing-production', False), ('existing-staging', False), ('registry-auth', False), ('registry-network', False), ('missing-python-evidence', False), ('python-version-drift', False)])
def test_publisher_executes_only_with_matching_evidence(tmp_path, monkeypatch, case, allowed):
    """The real publisher with a real OCI tar and inert transport; no registry write."""
    import os
    import tarfile
    for k, v in {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': ci.REPOSITORY,
                 'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_WORKFLOW_SHA': SHA}.items():
        monkeypatch.setenv(k, v)
    out = tmp_path / 'candidate'
    out.mkdir()
    descriptor = fixture_archive(out)
    image = descriptor['Id']
    identity = archive_identity(out / 'image.tar')
    data = dict(schema=2, sha=SHA, image_id=image, archive_sha256=ci.file_hash(out / 'image.tar'),
                version='active24-v3.8.4', dirty=case == 'dirty', oci=identity, context=ci.execution_context(SHA))
    (out / 'candidate.json').write_text(json.dumps(data))
    jobs = {k: {'result': 'success', 'outputs': {'context': json.dumps(ci.execution_context(SHA))}}
            for k in ['policy', 'regression', 'candidate', 'smoke']}
    from tests.test_active24_scan import write_scan_fixture
    from active24_scan import seal
    data['inputs'] = {'frontend/package-lock.json': ci.file_hash(ROOT / 'frontend/package-lock.json')}
    (out / 'candidate.json').write_text(json.dumps(data))
    from tests.test_active24_python import python_fixture
    python_fixture(out, data)
    if case == 'python-version-drift':
        evidence = json.loads((out / 'validation.json').read_text())
        evidence['python_inventories']['test-optional-backends-0']['packages'][0]['version'] = '99'
        (out / 'validation.json').write_text(json.dumps(evidence))
    validation_sha = ci.file_hash(out / 'validation.json')
    for job in ('candidate', 'regression'):
        jobs[job]['outputs']['validation_sha'] = validation_sha
    if case == 'missing-python-evidence':
        (out / 'validation.json').unlink()
    write_scan_fixture(out, data)
    seal(out, ROOT / 'frontend/package-lock.json')
    jobs['candidate']['outputs']['scan_sha'] = ci.file_hash(out / 'security-evidence.json')
    from tests.test_active24_risk import review_fixture
    from active24_approval import DOCUMENT
    reviews, raw = review_fixture(data, jobs['candidate']['outputs']['scan_sha'])
    (out / DOCUMENT).write_bytes(raw)
    receipt = {'schema': 2, 'context': data['context'], 'reviews': reviews}
    (out / 'risk-review.json').write_text(json.dumps(receipt))
    risk_sha = ci.file_hash(out / 'risk-review.json')
    if case == 'tampered-scan':
        (out / 'image-scan.json').write_text('{}')
    jobs['policy']['outputs']['publish'] = 'false' if case == 'rehearsal' else 'true'
    jobs['regression']['outputs'].update(validated_sha=SHA, level='L3')
    jobs['smoke']['outputs'].update(validated_sha='c' * 40 if case == 'wrong-smoke' else SHA, image_id=image)
    gate = dict(result='success', sha=SHA, image_id=image, jobs=jobs, context=ci.execution_context(SHA))
    if case in {'wrong-run', 'wrong-attempt', 'wrong-policy'}:
        field = {'wrong-run': 'run_id', 'wrong-attempt': 'run_attempt', 'wrong-policy': 'workflow_sha'}[case]
        other = dict(ci.execution_context(SHA)); other[field] = '2' if field != 'workflow_sha' else 'c' * 40
        jobs['regression']['outputs']['context'] = json.dumps(other)
    if case != 'missing-gate':
        (out / 'release-gate.json').write_text(json.dumps(gate))
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    tag_sha = 'c' * 40 if case == 'moved-tag' else SHA
    (bindir / 'git').write_text(f"#!/bin/sh\nif [ \"$1\" = ls-remote ]; then printf '{SHA}\\trefs/heads/main\\n{tag_sha}\\trefs/tags/active24-v3.8.4\\n'; else echo {SHA}; fi\n")
    if case == 'wrong-loaded-image': descriptor['Id'] = 'sha256:' + 'e' * 64
    with tarfile.open(out / 'image.tar') as archive:
        raw = archive.extractfile('blobs/sha256/' + identity['manifest_digest'][7:]).read().decode()
        root_raw = archive.extractfile('blobs/sha256/' + identity['root_digest'][7:]).read().decode()
    docker = f'''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
a=sys.argv[1:]
with open(os.environ['DOCKER_CALLS'],'a') as f:f.write(json.dumps(a)+'\\n')
if a[:2] == ['image','inspect']: print(json.dumps([{descriptor!r}]))
elif '--raw' in a: print({raw!r} if '@' in a[-1] else {root_raw!r})
elif '--format' in a:
    bad=({case!r}=='wrong-staging' and '-candidates:' in a[-1]) or ({case!r}=='wrong-production' and '-active24:' in a[-1])
    print('sha256:'+'f'*64 if bad else {identity['root_digest']!r})
elif a[:3] == ['buildx','imagetools','inspect']:
    if ({case!r}=='existing-production' and '-active24:' in a[-1]) or ({case!r}=='existing-staging' and '-candidates:' in a[-1]):sys.exit(0)
    if {case!r} in ['registry-auth','registry-network']:
        print('unauthorized' if {case!r}=='registry-auth' else 'connection timeout',file=sys.stderr);sys.exit(1)
    print('ERROR: '+a[-1]+': not found',file=sys.stderr);sys.exit(1)
elif a[0]=='push':
    if ({case!r}=='staging-failure' and '-candidates:' in a[-1]) or ({case!r}=='production-failure' and '-active24:' in a[-1]):sys.exit(2)
elif a[0] not in ['load','tag']: sys.exit(99)
'''
    (bindir / 'docker').write_text(docker)
    for path in bindir.iterdir(): path.chmod(0o755)
    (bindir / 'sitecustomize.py').write_text("""import io,json,urllib.request
from email.message import Message
class Response(io.BytesIO):
    def __init__(self,status,body):
        super().__init__(json.dumps(body).encode()); self.status=status
        self.headers=Message(); self.headers['Content-Type']='application/json'
class Transport:
    def open(self,request,timeout):
        if '/token?' in request.full_url:return Response(200,{'token':'fixture'})
        if '/tags/list?' in request.full_url:
            repo=request.full_url.split('/v2/')[1].split('/tags/')[0]
            return Response(200,{'name':repo,'tags':['older-release']})
        return Response(404,{'errors':[{'code':'MANIFEST_UNKNOWN'}]})
urllib.request.build_opener=lambda *a:Transport()
""")
    log = tmp_path / 'docker-calls'
    env = {**os.environ, 'PATH': f'{bindir}:' + os.environ['PATH'], 'DOCKER_CALLS': str(log),
           'UCM_PUBLISH_APPROVED': 'true', 'EXPECTED_IMAGE_ID': image, 'EXPECTED_RISK_SHA': risk_sha,
           'PYTHONPATH': str(bindir), 'ACTIVE24_GHCR_USER': 'fixture', 'ACTIVE24_GHCR_TOKEN': 'fixture',
           'EXPECTED_ARCHIVE_SHA': data['archive_sha256'], 'PYTHONOPTIMIZE': '1'}
    proc = subprocess.run(['bash', str(ROOT / 'scripts/ci/publish-active24.sh'), str(out), SHA, data['version']],
                          env=env, capture_output=True, text=True)
    assert (proc.returncode == 0) is allowed, proc.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    production_pushes = [call for call in calls if call[0] == 'push' and '-active24:' in call[-1]]
    assert len(production_pushes) == (1 if allowed or case in {'production-failure', 'wrong-production'} else 0)
    if allowed:
        assert len([c for c in calls if c[0] == 'push']) == 2
        assert json.loads((out / 'publication-state.json').read_text())['phase'] == 'completed'
    if case in {'production-failure', 'wrong-production'}:
        assert json.loads((out / 'publication-state.json').read_text())['phase'] == 'production_started'
    assert not any('build' in call for call in calls)


@pytest.mark.parametrize('filename,root_job', [('build-release.yml', 'validate-tag'), ('test-channel.yml', 'build-deb-sanity')])
def test_upstream_distribution_owner_guard(filename, root_job):
    condition = load(filename)['jobs'][root_job]['if']
    assert not evaluate(condition, {'github': {'repository': ci.REPOSITORY}})
    assert evaluate(condition, {'github': {'repository': 'NeySlim/ultimate-ca-manager'}})
