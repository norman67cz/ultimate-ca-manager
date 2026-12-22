"""Focused fail-closed checks for ACTIVE24 scanner and execution evidence."""
import json
import os
from pathlib import Path
import subprocess
import shutil

import pytest
from tests.test_active24_ci import ci, SHA
from tests.workflow_support import load, evaluate

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('mode', ['100755', '120000', '160000', None])
def test_documentation_mode_cannot_hide_executable_or_link(mode):
    assert ci.classify(['docs/guide.md'], modes={'docs/guide.md': mode}) == 'L3'


def test_prose_mode_and_deleted_regular_file_remain_documentation():
    assert ci.classify(['docs/guide.md'], modes={'docs/guide.md': '100644'}) == 'L1'


@pytest.mark.parametrize('path', ['docs/policy.md', 'docs/rulesets.md', 'docs/AGENTS.md', 'docs/ci.md', 'docs/../scripts/build.md',
                               '/docs/readme.md', 'docs//readme.md', 'docs/./readme.md'])
def test_policy_and_noncanonical_paths_fail_towards_full_regression(path):
    assert ci.classify([path], modes={path: '100644'}) == 'L3'


@pytest.mark.parametrize('attempt', ['', '0', '2', '01', 'false'])
def test_reruns_cannot_reuse_first_attempt_evidence(monkeypatch, attempt):
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REPOSITORY', ci.REPOSITORY)
    monkeypatch.setenv('GITHUB_RUN_ID', '123')
    monkeypatch.setenv('GITHUB_WORKFLOW_SHA', SHA)
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', attempt)
    with pytest.raises(ValueError):
        ci.execution_context(SHA)


@pytest.mark.parametrize('case,expected', [('clean', 0), ('frontend-high', 0), ('scanner-failure', 2),
                                        ('scanner-missing', 127), ('empty-output', 1), ('missing-coverage', 1),
                                        ('missing-python', 1)])
def test_scanner_errors_block_but_complete_findings_reach_policy(tmp_path, case, expected):
    from tests.test_active24_scan import candidate_fixture
    candidate_fixture(tmp_path)
    source = tmp_path / 'fixtures'
    source.mkdir()
    for path in tmp_path.glob('*.json'):
        shutil.copy(path, source / path.name)
    scanner = tmp_path / 'trivy'
    scanner.write_text('''#!/usr/bin/env python3
import json,sys,os
from pathlib import Path
args=sys.argv[1:]
case=CASE
assert not any(k.startswith('TRIVY_') for k in os.environ)
assert json.loads(Path(args[args.index('--config')+1]).read_text()) == {}
if case=='scanner-failure':sys.exit(2)
if case=='scanner-missing':sys.exit(127)
if '--download-db-only' in args:
    db=Path(args[args.index('--cache-dir')+1])/'db/trivy.db'
    db.parent.mkdir(parents=True); db.write_bytes(b'fixture database'); sys.exit(0)
source=Path(SOURCE)
if 'version' in args:
    print((source/'scanner-version.json').read_text());sys.exit(0)
out=Path(args[args.index('--output')+1])
if case=='empty-output':out.unlink(missing_ok=True);sys.exit(0)
report=json.loads((source/out.name).read_text())
kind='npm' if 'fs' in args else 'debian'
if out.name.endswith('-scan.json'):
    if case=='missing-python' and kind=='debian':report['Results']=[{'Type':'debian'}]
    if case=='missing-coverage':report['Results']=[]
    if case=='frontend-high' and 'fs' in args and '--exit-code' in args:
        report['Results'][0]['Vulnerabilities']=[{'VulnerabilityID':'CVE-fixture','PkgName':'fixture','InstalledVersion':'1','Severity':'HIGH'}]
out.write_text(json.dumps(report))
'''.replace('CASE', repr(case)).replace('SOURCE', repr(str(source))))
    scanner.chmod(0o755)
    result = subprocess.run(['bash', str(ROOT / 'scripts/ci/scan-active24.sh'), str(tmp_path)],
                            cwd=ROOT, env={**os.environ, 'TRIVY': str(scanner), 'TRIVY_SKIP_DIRS': '/opt/ucm/venv',
                                           'TRIVY_PKG_TYPES': 'os', 'TRIVY_CONFIG': 'untrusted.yaml'},
                            capture_output=True, text=True)
    assert result.returncode == expected, result.stderr
    assert (tmp_path / 'scan-completed-at.txt').exists() == (case in {'clean', 'frontend-high'})
    if case == 'frontend-high':
        from active24_scan import verify
        from active24_ci import file_hash
        candidate = json.loads((tmp_path / 'candidate.json').read_text())
        assert (tmp_path / 'image-scan.json').is_file() and (tmp_path / 'production-scan.json').is_file()
        verify(tmp_path, candidate, file_hash(tmp_path / 'security-evidence.json'))


def test_release_build_rejects_shared_cache_and_forces_fresh_inputs():
    script = (ROOT / 'scripts/ci/build-active24.sh').read_text()
    assert '--pull --no-cache' in script
    assert '--cache-from' not in script and '--cache-to' not in script
    assert 'UCM_ALLOW_DIRTY_BUILD' not in script


@pytest.mark.parametrize('workflow,job', [('active24-tests.yml', 'build-test'), ('build-active24-image.yml', 'candidate')])
def test_actual_workflow_build_adapter_reaches_uncached_builder(tmp_path, workflow, job):
    step = next(s for s in load(workflow)['jobs'][job]['steps']
                if 'build-active24.sh build' in s.get('run', ''))
    (tmp_path / 'scripts/ci').mkdir(parents=True)
    shutil.copy(ROOT / 'scripts/ci/build-active24.sh', tmp_path / 'scripts/ci/build-active24.sh')
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    (bindir / 'git').write_text(f'#!/bin/sh\nif [ "$1" = rev-parse ]; then echo {SHA}; fi\n')
    (bindir / 'docker').write_text('#!/bin/sh\nif [ "$1" = info ]; then echo \'[["driver-type","io.containerd.snapshotter.v1"]]\'; exit 0; fi\nprintf "%s\\n" "$*" > "$CALLS"\nexit 73\n')
    for path in bindir.iterdir(): path.chmod(0o755)
    env = {**os.environ, **step.get('env', {}), 'SOURCE_SHA': SHA, 'VERSION': 'sha-' + SHA[:12],
           'PATH': str(bindir) + ':' + os.environ['PATH'], 'RUNNER_TEMP': str(tmp_path),
           'CALLS': str(tmp_path / 'calls')}
    result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', step['run']],
                            cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode == 73, result.stderr
    call = (tmp_path / 'calls').read_text()
    assert call.startswith('buildx build --pull --no-cache ')


def test_generated_adapter_is_current_and_preserves_upstream_test_commands():
    result = subprocess.run(['python3', str(ROOT / 'scripts/ci/generate-active24-workflow.py'), '--check'],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    upstream = load('tests.yml')['jobs']
    generated = load('active24-tests.yml')['jobs']
    for key in ('ACTIVE24_API_KEY', 'ACTIVE24_API_SECRET', 'ACTIVE24_TEST_ZONE'):
        assert load('active24-tests.yml')['env'][key] == ''
    for name in ci.STANDARD | ci.REGRESSION - {'build-test'}:
        if name == 'build-test':
            continue  # Deliberate fork-specific candidate build and smoke adapter.
        from active24_python import ROLES
        before = [s['run'] for s in upstream[name]['steps'] if 'run' in s]
        if name in ROLES:
            before = [s.replace('pip install --upgrade pip\n', 'pip install --upgrade pip setuptools wheel\n') for s in before]
        after = [s['run'] for s in generated[name]['steps'] if 'run' in s]
        assert after[:len(before)] == before, name
        assert upstream[name].get('strategy') == generated[name].get('strategy'), name
        if name == 'test-e2e':
            assert generated[name]['timeout-minutes'] == 45
        elif 'timeout-minutes' in upstream[name]:
            assert generated[name]['timeout-minutes'] == upstream[name]['timeout-minutes'], name
        if name in ROLES:
            assert len(after) == len(before) + 1 and 'active24_python.py capture' in after[-1], name
        elif name != 'lint':
            assert after == before, name


def test_portable_validation_does_not_inherit_live_dns_credentials(tmp_path):
    python = tmp_path / 'python'
    python.write_text('#!/usr/bin/env python3\nimport os\nassert not any(os.environ.get(k) for k in ["ACTIVE24_API_KEY", "ACTIVE24_API_SECRET", "ACTIVE24_TEST_ZONE"])\n')
    python.chmod(0o755)
    result = subprocess.run(['bash', str(ROOT / 'scripts/ci/validate-active24.sh'), 'lint'],
                            env={**os.environ, 'PYTHON': str(python), 'ACTIVE24_API_KEY': 'fixture',
                                 'ACTIVE24_API_SECRET': 'fixture', 'ACTIVE24_TEST_ZONE': 'example.test'},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_all_generated_checkouts_use_the_selected_sha_and_upstream_fork_jobs_are_disabled():
    for name, job in load('active24-tests.yml')['jobs'].items():
        for step in job.get('steps', []):
            if step.get('uses', '').startswith('actions/checkout@'):
                assert step.get('with', {}).get('persist-credentials') is False
                assert "'dev'" not in step['with'].get('ref', '')
    for workflow in ['tests.yml', 'build-release.yml', 'release-smoke.yml', 'test-channel.yml', 'no-bot-attribution.yml']:
        jobs = load(workflow)['jobs']
        disabled = {n for n, j in jobs.items() if "github.repository != 'norman67cz/ultimate-ca-manager'" in j.get('if', '')}
        while True:
            previous = set(disabled)
            for name, job in jobs.items():
                needs = job.get('needs', [])
                needs = [needs] if isinstance(needs, str) else needs
                if needs and set(needs) <= disabled:
                    condition = job.get('if', '')
                    # Ordinary conditions have GitHub's implicit success() check.
                    if not any(fn in condition for fn in ['always()', 'failure()', 'cancelled()']):
                        disabled.add(name)
                    else:
                        context = {'github': {'repository': ci.REPOSITORY, 'ref': 'refs/tags/v3.8'},
                                   'inputs': {'dry_run': False},
                                   'needs': {n: {'result': 'skipped', 'outputs': {}} for n in needs}}
                        if not evaluate(condition, context):
                            disabled.add(name)
            if previous == disabled:
                break
        assert disabled == set(jobs), workflow


@pytest.mark.parametrize('path', [
    'frontend/src/services/apiClient.js', 'frontend/src/components/ForceEnroll2FA.jsx',
    'frontend/src/pages/AccountPage.jsx', 'backend/services/acme/dns_providers/active24.py',
    'backend/services/acme/dns_providers/other.py', 'frontend/src/lib/csrf.js',
    'docs/HSM_DOCKER.md', 'docs/installation/docker.md', 'docs/HA.md',
    'docs/API_REFERENCE.md', 'docs/ADMIN_GUIDE.md', 'CHANGELOG.md'])
def test_auth_paths_and_upstream_tested_documentation_require_regression(path):
    assert ci.classify([path], modes={path: '100644'}) == 'L3'


@pytest.mark.parametrize('old_mode,new_mode', [('100644', '100755'), ('100755', '100644'), ('120000', '100644')])
def test_plan_checks_old_and_new_document_modes(monkeypatch, tmp_path, old_mode, new_mode):
    base = 'b' * 40
    def fake_git(*args):
        if args[0] == 'rev-parse': return SHA
        if args[0] == 'diff': return 'docs/guide.md\0'
        if args[0] == 'ls-tree':
            mode = old_mode if args[-1] == base else new_mode
            return f'{mode} blob {SHA}\tdocs/guide.md\0'
        raise AssertionError(args)
    output = tmp_path / 'plan.json'
    monkeypatch.setattr(ci, 'git', fake_git)
    monkeypatch.setattr('sys.argv', ['active24_ci', 'plan', '--sha', SHA, '--base', base,
                                    '--head', SHA, '--output', str(output)])
    ci.main()
    assert json.loads(output.read_text())['level'] == 'L3'


@pytest.mark.parametrize('event,ref', [('push', 'refs/tags/active24-v3.8.4'),
                                      ('workflow_dispatch', 'refs/tags/active24-v3.8.4')])
def test_release_attribution_checks_previous_release_range(monkeypatch, event, ref):
    base = 'b' * 40
    calls = []
    def fake_git(*args):
        calls.append(args)
        if args[0] == 'describe': return 'active24-v3.8.3'
        if args[0] == 'rev-parse': return base
        if args[0] == 'cat-file': return ''
        if args[0] == 'rev-list': return SHA
        if args[0] == 'log': return 'fix(ci): valid change'
        raise AssertionError(args)
    monkeypatch.setattr(ci, 'git', fake_git)
    result = ci.attribution_evidence(event, SHA, ref=ref)
    assert result['base'] == base and result['head'] == SHA
    assert ('rev-list', f'{base}..{SHA}') in calls
    assert next(c for c in calls if c[0] == 'describe')[-1] == SHA + '^'



@pytest.mark.parametrize('event', ['pull_request', 'push', 'workflow_dispatch'])
@pytest.mark.parametrize('case,error', [
    ('approved', None),
    ('unapproved_upstream', 'bot attribution'),
    ('unapproved_fork', 'bot attribution'),
    ('same_message_new_sha', 'bot attribution'),
    ('fork_exception', 'unproven upstream attribution exception'),
    ('missing_anchor', 'unproven upstream attribution exception'),
    ('invalid_anchor', 'invalid upstream attribution exception'),
    ('clean', None),
])
def test_upstream_attribution_exception_requires_exact_sha_and_real_ancestry(tmp_path, monkeypatch, event, case, error):
    monkeypatch.setattr(ci, 'ROOT', tmp_path)
    ci.git('init', '-q')
    ci.git('config', 'user.name', 'Attribution Test')
    ci.git('config', 'user.email', 'attribution-test@example.invalid')
    ci.git('config', 'commit.gpgsign', 'false')

    def commit(message):
        ci.git('commit', '-q', '--allow-empty', '-m', message)
        return ci.git('rev-parse', 'HEAD')

    base = commit('synthetic prior release')
    ci.git('tag', 'active24-v0.0.1')
    blocked = 'Co-authored-by: Synthetic <noreply@anthropic.com>'
    approved_message = 'upstream change\n\n' + blocked
    approved = commit(approved_message)
    upstream = commit('synthetic upstream release')
    unapproved_upstream = commit('unapproved upstream change\n\n' + blocked)
    ci.git('checkout', '-q', '--detach', base)
    fork = commit('fork change\n\n' + blocked)
    ci.git('checkout', '-q', '--detach', upstream)
    same_message = commit(approved_message)
    ci.git('checkout', '-q', '--detach', base)
    clean = commit('ordinary fork change')
    head = {
        'approved': upstream,
        'unapproved_upstream': unapproved_upstream,
        'unapproved_fork': fork,
        'same_message_new_sha': same_message,
        'fork_exception': fork,
        'missing_anchor': upstream,
        'invalid_anchor': upstream,
        'clean': clean,
    }[case]
    exceptions = {approved: unapproved_upstream if case == 'unapproved_upstream' else upstream}
    if case == 'fork_exception':
        exceptions[fork] = upstream
    elif case == 'missing_anchor':
        exceptions[approved] = 'e' * 40
    elif case == 'invalid_anchor':
        exceptions[approved] = 'refs/heads/upstream'
    elif case == 'clean':
        exceptions[clean] = 'refs/heads/upstream'
    monkeypatch.setattr(ci, 'UPSTREAM_ATTRIBUTION_EXCEPTIONS', exceptions)
    arguments = dict(base=base, head=head) if event == 'pull_request' else dict(ref='refs/tags/active24-v0.0.2')
    if error:
        with pytest.raises(ValueError, match=error):
            ci.attribution_evidence(event, head, **arguments)
    else:
        evidence = ci.attribution_evidence(event, head, **arguments)
        assert evidence['result'] == 'success'
        assert (evidence['base'], evidence['head']) == (base, head)
        expected = [{'commit': approved, 'upstream_commit': upstream}] if case == 'approved' else []
        assert evidence['upstream_exceptions'] == expected


def test_manual_nonrelease_attribution_is_not_reported_as_checked(monkeypatch):
    monkeypatch.setattr(ci, 'git', lambda *args: pytest.fail('must not inspect an invented range'))
    assert ci.attribution_evidence('workflow_dispatch', SHA, ref='refs/heads/main')['result'] == 'not_applicable'


def test_release_missing_prior_history_does_not_skip_attribution(monkeypatch):
    def missing(*args): raise subprocess.CalledProcessError(128, args)
    monkeypatch.setattr(ci, 'git', missing)
    with pytest.raises(subprocess.CalledProcessError): ci.attribution_evidence('push', SHA)


def test_publisher_requires_environment_credential_without_github_token_fallback():
    job = load('build-active24-image.yml')['jobs']['publish']
    assert job['environment'] == 'active24-production'
    assert job['permissions'] == {'contents': 'read', 'actions': 'read'}
    login = next(s for s in job['steps'] if s.get('uses', '').startswith('docker/login-action@'))
    assert login['with']['password'] == '${{ secrets.ACTIVE24_GHCR_TOKEN }}'
    assert 'GITHUB_TOKEN' not in json.dumps(job)
