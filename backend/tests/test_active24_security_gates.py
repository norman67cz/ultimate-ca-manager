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


@pytest.mark.parametrize('case,expected', [('clean', 0), ('frontend-high', 1), ('scanner-failure', 2),
                                        ('scanner-missing', 127), ('empty-output', 1), ('missing-coverage', 1),
                                        ('missing-python', 1)])
def test_scanner_failures_and_frontend_findings_block(tmp_path, case, expected):
    (tmp_path / 'candidate.json').write_text(json.dumps({'image_id': 'sha256:' + 'b' * 64}))
    scanner = tmp_path / 'trivy'
    scanner.write_text('''#!/usr/bin/env python3
import json,sys,os
from pathlib import Path
args=sys.argv[1:]
case=CASE
assert not any(k.startswith('TRIVY_') for k in os.environ)
assert json.loads(Path(args[args.index('--config')+1]).read_text()) == {}
if '--version' in args:
    print('Version: fixture');sys.exit(0)
if case=='scanner-failure':sys.exit(2)
if case=='scanner-missing':sys.exit(127)
out=Path(args[args.index('--output')+1])
if case=='empty-output':sys.exit(0)
kind='npm' if 'fs' in args else 'debian'
report={'Results':[{'Type':kind,'Vulnerabilities':[]}]}
if kind=='debian' and case!='missing-python':report['Results'].append({'Type':'python-pkg'})
if case=='missing-coverage':report={'Results':[]}
if case=='frontend-high' and 'fs' in args and '--exit-code' in args:
    report['Results'][0]['Vulnerabilities']=[{'Severity':'HIGH'}]
out.write_text(json.dumps(report))
'''.replace('CASE', repr(case)))
    scanner.chmod(0o755)
    result = subprocess.run(['bash', str(ROOT / 'scripts/ci/scan-active24.sh'), str(tmp_path)],
                            cwd=ROOT, env={**os.environ, 'TRIVY': str(scanner), 'TRIVY_SKIP_DIRS': '/opt/ucm/venv',
                                           'TRIVY_PKG_TYPES': 'os', 'TRIVY_CONFIG': 'untrusted.yaml'},
                            capture_output=True, text=True)
    assert result.returncode == expected, result.stderr
    assert (tmp_path / 'scan-completed-at.txt').exists() == (case == 'clean')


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
        before = [s['run'] for s in upstream[name]['steps'] if 'run' in s]
        after = [s['run'] for s in generated[name]['steps'] if 'run' in s]
        assert after[:len(before)] == before, name
        assert upstream[name].get('strategy') == generated[name].get('strategy'), name
        if 'timeout-minutes' in upstream[name]:
            assert generated[name]['timeout-minutes'] == upstream[name]['timeout-minutes'], name
        if name != 'lint':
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
