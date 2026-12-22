#!/usr/bin/env python3
"""Derive the fork test adapter from upstream jobs, without maintaining a copy.

Run after every upstream sync; --check rejects stale generated YAML. This generator
does not select a trusted policy revision or grant publication authorization.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import re

import yaml
from active24_ci import STANDARD, REGRESSION
from active24_python import ROLES

ROOT = Path(__file__).resolve().parents[2]


def generate():
    upstream = yaml.safe_load((ROOT / '.github/workflows/tests.yml').read_text())
    adapter = yaml.safe_load((ROOT / 'scripts/ci/active24-validation.yml').read_text())
    if set(upstream['jobs']) != STANDARD | REGRESSION:
        raise ValueError('upstream job inventory changed: review and update the adapter explicitly')
    jobs = copy.deepcopy(upstream['jobs'])
    profiles = {}
    for name, job in jobs.items():
        job['if'] = "needs.scope.outputs.level == 'L3'" if name in REGRESSION else "needs.scope.outputs.level != 'L1'"
        job['needs'] = ['scope', *job.get('needs', [])]
        job.setdefault('timeout-minutes', 60)
        if name == 'test-e2e':
            job['timeout-minutes'] = 45
        for step in job.get('steps', []):
            if 'uses' in step and not re.fullmatch(r'[^@]+@[0-9a-f]{40}', step['uses']):
                raise ValueError('unpinned upstream action: ' + step['uses'])
            if step.get('uses', '').startswith('actions/checkout@'):
                step.setdefault('with', {}).update(ref='${{ needs.scope.outputs.sha }}', **{'persist-credentials': False})
        if name in ROLES:
            matrix = job.get('strategy', {}).get('matrix', {})
            if 'exclude' in matrix or ('include' in matrix and len(matrix) != 1):
                raise ValueError('Review changed Python matrix: ' + name)
            count = len(matrix['include']) if 'include' in matrix else math.prod(len(v) for v in matrix.values())
            for index in range(count):
                profiles[f'{name}-{index}'] = {'job': name, 'profile': ROLES[name]}
            # Match the existing Dockerfile's packaging tools, without pinning
            # application dependencies or replacing upstream test commands.
            for step in job['steps']:
                if 'run' in step:
                    step['run'] = step['run'].replace('pip install --upgrade pip\n',
                                                      'pip install --upgrade pip setuptools wheel\n')
            job['steps'].extend([
                {'name': 'Record ACTIVE24 regression Python inventory',
                 'env': {'SOURCE_SHA': '${{ needs.scope.outputs.sha }}',
                         'MATRIX_INDEX': '${{ strategy.job-index || 0 }}'},
                 'run': f'python scripts/ci/active24_python.py capture --sha "$SOURCE_SHA" --job {name} '
                        '--index "$MATRIX_INDEX" --directory "$RUNNER_TEMP/python-inventory"'},
                {'uses': 'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9',
                 'with': {'name': 'active24-python-${{ github.run_id }}-${{ github.run_attempt }}-' + name + '-${{ strategy.job-index || 0 }}',
                          'path': '${{ runner.temp }}/python-inventory/*.json',
                          'if-no-files-found': 'error', 'retention-days': 14}}])
        if name == 'lint':
            job['steps'].append({'name': 'Check ACTIVE24 adapter', 'run':
                'pip install PyYAML==6.0.3\npython3 scripts/ci/generate-active24-workflow.py --check\n'
                'ruff check scripts/ci/active24*.py scripts/ci/generate-active24-workflow.py --select F --ignore F401,F541,F811,F841'})
        if name == 'test-backend-postgres-app':
            for step in job['steps']:
                if step.get('timeout-minutes') == 30:
                    step['timeout-minutes'] = 45
    # Fork-only control and candidate build/smoke jobs. All other test commands,
    # service definitions and matrices are consumed directly from upstream.
    adapter['jobs'] = {**jobs, **adapter['jobs']}
    gate = next(step for step in adapter['jobs']['required']['steps'] if step.get('id') == 'gate')
    gate['env']['PYTHON_PROFILES'] = json.dumps(profiles, sort_keys=True)
    adapter.setdefault('env', {})['PYTEST_ADDOPTS'] = "-m 'not ha and not active24_live'"
    # Upstream commands with their own -m override PYTEST_ADDOPTS. No CI profile
    # may become a live DNS test merely because credentials exist in the executor.
    for key in ('ACTIVE24_API_KEY', 'ACTIVE24_API_SECRET', 'ACTIVE24_TEST_ZONE'):
        adapter['env'][key] = ''
    # Preserve upstream's audited version annotations despite YAML regeneration.
    annotations = {}
    for path in (ROOT / '.github/workflows').glob('*.yml'):
        if path.name.startswith('active24-'):
            continue
        annotations.update(re.findall(r'uses: ([^\s]+@[0-9a-f]{40})\s+# (v[^\s]+)', path.read_text()))
    text = yaml.safe_dump(adapter, sort_keys=False, width=120)
    text = re.sub(r'(uses: )([^\s]+@[0-9a-f]{40})',
                  lambda m: m[0] + (' # ' + annotations[m[2]] if m[2] in annotations else ''), text)
    return '# Generated by scripts/ci/generate-active24-workflow.py; do not edit by hand.\n' + text


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    path = ROOT / '.github/workflows/active24-tests.yml'
    expected = generate()
    if args.check:
        if not path.exists() or path.read_text() != expected:
            raise SystemExit('ACTIVE24 workflow is stale; regenerate and review the diff')
    else:
        path.write_text(expected)
