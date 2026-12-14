"""The HA bench runs in CI as shards that together are every file of tests/ha, once each: in one
job it outlasts the job's time limit. It runs every night on dev and on a manual run with `ha`."""
import pathlib
import re
import subprocess

import pytest

from tests.workflow_support import evaluate, github_context, load, render

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHARD = ROOT / 'scripts' / 'ci' / 'ha-bench-shard.sh'
WORKFLOW = ROOT / '.github' / 'workflows' / 'tests.yml'


def _shard(*args, check=True):
    return subprocess.run([str(SHARD), *args], cwd=ROOT / 'backend', capture_output=True, text=True,
                          check=check)


def _names():
    return _shard('--list').stdout.split()


def _job():
    """The text of the HA bench job in the workflow."""
    text = WORKFLOW.read_text()
    start = text.index('\n  test-ha-bench:')
    end = re.search(r'\n  [a-z][a-z0-9-]*:\n', text[start + 1:])
    return text[start:start + 1 + end.start()] if end else text[start:]


def test_the_shards_together_are_every_bench_file_once():
    backend = ROOT / 'backend'
    every = sorted(str(f.relative_to(backend)) for f in (backend / 'tests' / 'ha').rglob('test_*.py'))
    assert every
    dealt = [f for name in _names() for f in _shard(name).stdout.split()]
    assert sorted(dealt) == every
    assert all(_shard(name).stdout.split() for name in _names()), 'an empty shard'


def test_the_workflow_runs_each_shard_and_no_other():
    job = load('tests.yml')['jobs']['test-ha-bench']
    assert sorted(job['strategy']['matrix']['shard']) == sorted(_names())
    assert job['strategy']['fail-fast'] is False
    assert any('validate-active24.sh ha' in s.get('run', '') for s in job['steps'])


def test_the_bench_is_never_run_whole_in_one_job():
    assert not re.search(r'pytest[^\n]*-m ha tests/ha\s*\n', _job())


@pytest.mark.parametrize('args', [(), ('nope',)])
def test_an_unknown_shard_is_refused(args):
    assert _shard(*args, check=False).returncode == 2


def test_a_test_file_in_a_subfolder_of_the_bench_lands_in_the_rest_shard(tmp_path):
    for sub in ('tests/ha', 'tests/ha/nested/deeper'):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    for name in ('tests/ha/test_jobs.py', 'tests/ha/test_top.py', 'tests/ha/nested/test_sub.py',
                 'tests/ha/nested/deeper/test_deep.py', 'tests/ha/nested/helper.py'):
        (tmp_path / name).write_text('')
    rest = subprocess.run([str(SHARD), 'rest'], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert rest.stdout.split() == ['tests/ha/nested/deeper/test_deep.py', 'tests/ha/nested/test_sub.py',
                                   'tests/ha/test_top.py']


@pytest.mark.parametrize('level,runs', [('L1', False), ('L2', False), ('L3', True)])
def test_the_bench_runs_for_full_regression(level, runs):
    job = load('tests.yml')['jobs']['test-ha-bench']
    assert bool(evaluate(job['if'], {'needs': {'scope': {'outputs': {'level': level}}}})) is runs


def test_the_bench_checks_out_the_planned_sha():
    job = load('tests.yml')['jobs']['test-ha-bench']
    checkout = next(s for s in job['steps'] if 'actions/checkout' in s.get('uses', ''))
    assert render(checkout['with']['ref'], {'needs': {'scope': {'outputs': {'sha': 'a' * 40}}}}) == 'a' * 40
