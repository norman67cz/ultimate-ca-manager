"""L1/L2/L3 scheduling and preserved PostgreSQL partitions."""
import os
import shutil
import subprocess

import pytest
from tests.workflow_support import ROOT, evaluate, load, triggers
from tests.test_active24_ci import ci


@pytest.mark.parametrize('level', ['L1', 'L2', 'L3'])
def test_scope_drives_exact_job_set(level):
    jobs = load('tests.yml')['jobs']
    ctx = {'needs': {'scope': {'outputs': {'level': level}}}}
    selected = {name for name in ci.STANDARD | ci.REGRESSION if evaluate(jobs[name]['if'], ctx)}
    assert selected == (set() if level == 'L1' else ci.STANDARD if level == 'L2' else ci.STANDARD | ci.REGRESSION)


def test_pr_has_no_path_filter_and_schedule_is_weekly():
    on = triggers(load('tests.yml'))
    assert on['pull_request'] == {'branches': ['main']}
    assert on['schedule'] == [{'cron': '17 4 * * 1'}]
    assert 'push' not in on
    assert on['workflow_call']['inputs']['source_sha']['required'] is True


def test_two_postgres_parts_preserve_commands_and_unprivileged_role(tmp_path):
    job = load('tests.yml')['jobs']['test-backend-postgres']
    assert [p['part'] for p in job['strategy']['matrix']['include']] == ['marked', 'opt-in']
    assert job['strategy']['fail-fast'] is False
    assert job['services']['postgres']['image'] == 'postgres:16'
    role = next(s['run'] for s in job['steps'] if 'CREATE ROLE' in s.get('run', ''))
    assert 'NOSUPERUSER' in role and 'CREATE DATABASE ucm_migtest' in role
    step = next(s for s in job['steps'] if 'validate-active24.sh pg ' in s.get('run', ''))
    assert step['env']['UCM_TEST_PG_URL'].startswith('postgresql://ucm_migtest:')
    (tmp_path / 'scripts/ci').mkdir(parents=True)
    (tmp_path / 'backend').mkdir()
    shutil.copy(ROOT / 'scripts/ci/validate-active24.sh', tmp_path / 'scripts/ci/validate-active24.sh')
    log = tmp_path / 'calls'
    python = tmp_path / 'python'
    python.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n')
    python.chmod(0o755)
    env = {**os.environ, 'PYTHON': str(python), 'CALLS': str(log),
           'UCM_TEST_PG_URL': 'postgresql://test', 'UCM_TEST_POSTGRES_URL': 'postgresql://test'}
    for part in ['marked', 'opt-in']:
        subprocess.run(['bash', 'scripts/ci/validate-active24.sh', 'pg', part], cwd=tmp_path, env=env, check=True)
    lines = log.read_text().splitlines()
    assert '-m postgres tests/' in lines[0]
    expected = ['test_backup_cross_installation.py', 'test_restore_reference_resolution_pg.py',
                'test_database_migration_matrix.py', 'test_database_migration_scale.py', 'test_database_admin.py',
                'test_migration_runner_pg.py', 'test_scep_intune_ca_lock_pg.py']
    assert lines[1].split()[3:] == ['tests/' + f for f in expected]
