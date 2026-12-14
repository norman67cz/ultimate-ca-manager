"""Sequential/order tests remain mandatory L3 with bounded diagnostic random pass."""
import os
import subprocess
import sys

import pytest
from tests.workflow_support import ROOT, evaluate, github_context, load, render


def _job():
    return load('tests.yml')['jobs']['test-backend-sequential']


def _random_step():
    return next(s for s in _job()['steps'] if 'random order' in s.get('name', ''))


@pytest.mark.parametrize('level,expected', [('L1', False), ('L2', False), ('L3', True)])
def test_sequential_and_order_follow_full_profile(level, expected):
    ctx = {'needs': {'scope': {'outputs': {'level': level}}}, 'steps': {'deterministic': {'outcome': 'success'}}}
    assert bool(evaluate(_job()['if'], ctx)) is expected
    assert bool(evaluate(_random_step()['if'], ctx)) is expected
    assert _random_step()['continue-on-error'] is True  # diagnostic only, deterministic pass blocks


def test_every_checkout_uses_the_planned_immutable_sha():
    for job in ['test-backend-sequential', 'test-ha-bench', 'test-backend-faults']:
        checkout = next(s for s in load('tests.yml')['jobs'][job]['steps'] if 'actions/checkout' in s.get('uses', ''))
        assert render(checkout['with']['ref'], {'needs': {'scope': {'outputs': {'sha': 'a' * 40}}}}) == 'a' * 40


def test_only_pr_updates_cancel_old_validation():
    conf = load('tests.yml')['concurrency']
    groups = []
    for sha in ['a' * 40, 'b' * 40]:
        ctx = {'github': github_context('pull_request', 'refs/pull/42/merge', sha=sha,
                                       event={'pull_request': {'number': 42}}), 'inputs': {}}
        # github.event.pull_request.number is the actual group input.
        assert evaluate(conf['cancel-in-progress'], ctx)
        groups.append(render(conf['group'], ctx))
    assert groups[0] == groups[1]
    for event in ['workflow_dispatch', 'schedule', 'push']:
        ctx = {'github': github_context(event, 'refs/tags/active24-v3.8.4'), 'inputs': {}}
        assert not evaluate(conf['cancel-in-progress'], ctx)
    assert load('build-active24-image.yml')['concurrency']['cancel-in-progress'] is False


def test_only_the_sequential_job_has_its_own_group():
    # Whole-workflow concurrency now coordinates all shards consistently.
    assert not any('concurrency' in j for j in load('tests.yml')['jobs'].values())


def test_the_job_limit_leaves_the_random_pass_its_whole_step():
    assert _job()['timeout-minutes'] - _random_step()['timeout-minutes'] >= 105
    assert 'timeout 40m pytest' in _random_step()['run']
    assert _random_step()['timeout-minutes'] > 40


def _collected(arguments):
    result = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider', *arguments],
                            cwd=ROOT / 'backend', capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return [line for line in result.stdout.splitlines() if '::' in line]


def test_sequential_excludes_ha_and_slow_but_shards_keep_slow():
    script = (ROOT / 'scripts/ci/validate-active24.sh').read_text()
    marker = 'not ha and not slow and not active24_live'
    assert marker in script
    plain = 'tests/test_workflow_sequential.py::test_only_the_sequential_job_has_its_own_group'
    slow = 'tests/test_package_leftover_retry_data_link.py'
    assert _collected(['-m', marker, slow, 'tests/ha/test_startup.py', plain]) == [plain]
    assert any(line.startswith(slow) for line in _collected([slow]))
    assert 'backend) export SHARD_EXCLUDE=' in script
    assert 'faults) sharded 7 ../scripts/ci/fault-scenario-tests.txt load' in script
