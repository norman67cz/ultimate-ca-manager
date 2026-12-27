"""SEC-08: actual inventories, matrix completeness and evidence binding."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest
from tests.test_active24_ci import ci, SHA, results, release_results, IMAGE
from tests.workflow_support import load

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/ci'))
import active24_python as parity


def expected_profiles():
    step = next(s for s in load('active24-tests.yml')['jobs']['required']['steps'] if s.get('id') == 'gate')
    return json.loads(step['env']['PYTHON_PROFILES'])


def python_fixture(out, candidate, level='L3'):
    rows = [{'name': name, 'version': '1.0'} for name in
            ('Flask', 'cryptography', 'gssapi', 'krb5', 'decorator', 'pip', 'setuptools', 'wheel')]
    (out / 'runtime-python.json').write_text(json.dumps(rows))
    candidate['runtime_python_sha256'] = ci.file_hash(out / 'runtime-python.json')
    profiles = {k: v for k, v in expected_profiles().items()
                if level != 'L1' and (level == 'L3' or v['job'] not in ci.REGRESSION)}
    inventories = {key: dict(schema=1, context=candidate['context'], id=key, **profile,
                  packages=[r for r in rows if profile['profile'] == 'full' or r['name'] not in parity.KERBEROS_ONLY]
                  + [{'name': 'pytest', 'version': '9.2.0'}]) for key, profile in profiles.items()}
    evidence = ci.validation_gate(level, SHA, SHA, results(level))
    evidence.update(python_profiles=profiles, python_inventories=inventories)
    (out / 'candidate.json').write_text(json.dumps(candidate))
    (out / 'validation.json').write_text(json.dumps(evidence))
    return evidence


def candidate():
    return dict(schema=2, sha=SHA, context=ci.execution_context(SHA))


def test_runtime_parity_full_and_base_profiles_and_test_only_extras(tmp_path):
    python_fixture(tmp_path, candidate())
    digest = ci.file_hash(tmp_path / 'validation.json')
    assert parity.verify(tmp_path, digest) == digest


@pytest.mark.parametrize('case', ['missing-file', 'wrong-hash', 'missing-inventory', 'missing-shard', 'extra-shard',
    'missing-job', 'missing-package', 'missing-kerberos-full', 'mismatch-full', 'mismatch-base', 'mismatch-kerberos-base',
    'empty-runtime', 'duplicate-runtime', 'tampered-runtime', 'foreign-run', 'foreign-attempt', 'foreign-sha',
    'wrong-profile', 'not-l3', 'failed-job', 'missing-packaging-tool', 'malformed-package'])
def test_bad_runtime_evidence_blocks(tmp_path, case):
    data = candidate()
    evidence = python_fixture(tmp_path, data)
    inventories = evidence['python_inventories']
    full = inventories['test-optional-backends-0']
    base = inventories['test-backend-0']
    if case == 'missing-inventory': evidence.pop('python_inventories')
    elif case == 'missing-shard': inventories.pop('test-backend-1')
    elif case == 'extra-shard': inventories['test-backend-999'] = copy.deepcopy(base)
    elif case == 'missing-job':
        evidence['python_profiles'].pop('test-optional-backends-0'); inventories.pop('test-optional-backends-0')
    elif case == 'missing-package': base['packages'] = [r for r in base['packages'] if r['name'] != 'cryptography']
    elif case == 'missing-packaging-tool': full['packages'] = [r for r in full['packages'] if r['name'] != 'wheel']
    elif case == 'missing-kerberos-full': full['packages'] = [r for r in full['packages'] if r['name'] != 'gssapi']
    elif case == 'mismatch-full': full['packages'][0]['version'] = '2.0'
    elif case == 'mismatch-base': base['packages'][0]['version'] = '2.0'
    elif case == 'mismatch-kerberos-base': base['packages'].append({'name': 'krb5', 'version': '2.0'})
    elif case in {'empty-runtime', 'duplicate-runtime', 'tampered-runtime'}:
        runtime = [] if case == 'empty-runtime' else [{'name': 'flask', 'version': '1'}, {'name': 'Flask', 'version': '1'}]
        (tmp_path / 'runtime-python.json').write_text(json.dumps(runtime))
        if case != 'tampered-runtime': data['runtime_python_sha256'] = ci.file_hash(tmp_path / 'runtime-python.json')
    elif case.startswith('foreign-'):
        field = {'foreign-run': 'run_id', 'foreign-attempt': 'run_attempt', 'foreign-sha': 'sha'}[case]
        full['context'] = {**full['context'], field: 'foreign'}
    elif case == 'wrong-profile': full['profile'] = 'base'
    elif case == 'not-l3': evidence['level'] = 'L2'
    elif case == 'failed-job': evidence['jobs']['test-backend-faults']['result'] = 'skipped'
    elif case == 'malformed-package': full['packages'][0]['version'] = ''
    (tmp_path / 'candidate.json').write_text(json.dumps(data))
    (tmp_path / 'validation.json').write_text(json.dumps(evidence))
    digest = ci.file_hash(tmp_path / 'validation.json')
    if case == 'wrong-hash': digest = '0' * 64
    if case == 'missing-file': (tmp_path / 'validation.json').unlink()
    with pytest.raises((ValueError, KeyError, FileNotFoundError)):
        parity.verify(tmp_path, digest)


@pytest.mark.parametrize('level', ['L1', 'L2', 'L3'])
def test_collection_requires_exact_matrix_but_allows_documentation(tmp_path, level):
    evidence = python_fixture(tmp_path, candidate(), level)
    directory = tmp_path / 'inventories'; directory.mkdir()
    for key, item in evidence['python_inventories'].items():
        (directory / (key + '.json')).write_text(json.dumps(item))
    collected = parity.collect(directory, expected_profiles(), ci.validation_gate(level, SHA, SHA, results(level)))
    assert collected == evidence
    if level != 'L1':
        next(directory.iterdir()).unlink()
        with pytest.raises(ValueError, match='matrix'):
            parity.collect(directory, expected_profiles(), ci.validation_gate(level, SHA, SHA, results(level)))


def test_capture_reads_actual_interpreter_and_canonicalizes_names(tmp_path):
    script = Path(parity.__file__)
    subprocess.run([sys.executable, str(script), 'capture', '--sha', SHA, '--job', 'test-optional-backends',
                    '--directory', str(tmp_path)], check=True)
    evidence = json.loads((tmp_path / 'test-optional-backends-0.json').read_text())
    installed = parity.packages(evidence['packages'])
    assert installed['pytest'] == parity.importlib.metadata.version('pytest')
    assert parity.packages([{'name': 'Example_Name.foo', 'version': '1'}]) == {'example-name-foo': '1'}
    with pytest.raises(ValueError):
        parity.packages([{'name': 'Example_Name.foo', 'version': '1'}, {'name': 'example-name-foo', 'version': '1'}])


@pytest.mark.parametrize('job,value', [('regression', ''), ('candidate', ''), ('regression', 'a' * 64), ('candidate', 'b' * 64)])
def test_release_gate_requires_the_same_validation_digest(job, value):
    state = release_results()
    state[job]['outputs']['validation_sha'] = value
    with pytest.raises(ValueError, match='Python regression'):
        ci.release_gate(SHA, state, SHA, 'L3', SHA, IMAGE, IMAGE)


def test_generated_profiles_cover_every_authoritative_matrix_slot():
    workflow = load('active24-tests.yml')
    expected = expected_profiles()
    upstream = load('tests.yml')['jobs']
    assert upstream['test-backend-postgres-app']['strategy']['matrix']['shard'] == [1, 2, 3, 4]
    matrix_slots = {}
    for job, role in parity.ROLES.items():
        matrix = upstream[job].get('strategy', {}).get('matrix', {})
        if 'include' in matrix:
            count = len(matrix['include'])
        else:
            count = 1
            for values in matrix.values():
                count *= len(values)
        for index in range(count):
            matrix_slots[f'{job}-{index}'] = {'job': job, 'profile': role}
    assert len(matrix_slots) == 22
    assert expected == matrix_slots
    for job in parity.ROLES:
        steps = workflow['jobs'][job]['steps']
        assert 'active24_python.py capture' in steps[-2]['run']
        assert 'if' not in steps[-2] and 'continue-on-error' not in steps[-2]
        assert steps[-1]['with']['if-no-files-found'] == 'error'
    release = load('build-active24-image.yml')['jobs']
    runs = [s.get('run', '') for s in release['candidate']['steps']]
    assert next(i for i, s in enumerate(runs) if 'active24_python.py verify' in s) < next(i for i, s in enumerate(runs) if 'scan-active24.sh' in s)


@pytest.mark.parametrize('level', ['L1', 'L2', 'L3'])
def test_actual_required_step_collects_and_seals_python_evidence(tmp_path, level):
    import os
    root = Path(__file__).resolve().parents[2]
    evidence = python_fixture(tmp_path, candidate(), level)
    directory = tmp_path / 'python-inventories'; directory.mkdir()
    for key, item in evidence['python_inventories'].items():
        (directory / (key + '.json')).write_text(json.dumps(item))
    (tmp_path / 'plan').mkdir()
    (tmp_path / 'plan/plan.json').write_text(json.dumps({'sha': SHA, 'level': level}))
    bindir = tmp_path / 'bin'; bindir.mkdir()
    (bindir / 'git').write_text('#!/bin/sh\necho ' + SHA + '\n')
    (bindir / 'git').chmod(0o755)
    step = next(s for s in load('active24-tests.yml')['jobs']['required']['steps'] if s.get('id') == 'gate')
    output = tmp_path / 'github-output'
    env = {**os.environ, 'RUNNER_TEMP': str(tmp_path), 'GITHUB_OUTPUT': str(output),
           'PATH': str(bindir) + ':' + os.environ['PATH'], 'RESULTS': json.dumps(results(level)),
           'PYTHON_PROFILES': step['env']['PYTHON_PROFILES']}
    run = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', step['run']], cwd=root, env=env,
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    actual = json.loads((tmp_path / 'validation.json').read_text())
    assert actual == evidence
    assert 'validation_sha=' + ci.file_hash(tmp_path / 'validation.json') in output.read_text()
