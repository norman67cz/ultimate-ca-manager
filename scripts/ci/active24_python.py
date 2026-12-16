#!/usr/bin/env python3
"""Installed-version parity, not a lockfile or proof of bitwise reproducibility."""
import argparse
import importlib.metadata
import json
from pathlib import Path
import re

from active24_ci import execution_context, file_hash, REGRESSION, validation_gate

# These upstream jobs execute application regressions. Helm, lint/security,
# frontend and FIPS builds have different purposes, not runtime parity authority.
ROLES = {name: 'base' for name in (
    'test-backend', 'test-backend-faults', 'test-backend-sequential',
    'test-backend-postgres', 'test-backend-postgres-app', 'test-ha-bench', 'test-e2e')}
ROLES['test-optional-backends'] = 'full'
# Upstream's base profile omits pyspnego[kerberos]. Its current extra closure is
# gssapi -> decorator, krb5. A new missing dependency fails closed for review.
KERBEROS_ONLY = {'gssapi', 'krb5', 'decorator'}


def packages(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('Missing Python inventory')
    result = {}
    for row in rows:
        name, version = row.get('name'), row.get('version')
        if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name)
                or not isinstance(version, str) or not version.strip() or version != version.strip()):
            raise ValueError('Invalid Python distribution')
        name = re.sub(r'[-_.]+', '-', name).lower()
        if name in result:
            raise ValueError('Duplicate Python distribution: ' + name)
        result[name] = version
    return result


def profile_set(profiles, level):
    if level not in {'L1', 'L2', 'L3'} or not isinstance(profiles, dict):
        raise ValueError('Invalid Python profile inventory')
    expected_jobs = set() if level == 'L1' else set(ROLES) - (REGRESSION if level == 'L2' else set())
    if {p.get('job') for p in profiles.values()} != expected_jobs:
        raise ValueError('Missing/unexpected authoritative Python job')
    for key, profile in profiles.items():
        if (profile.get('profile') != ROLES.get(profile.get('job'))
                or not re.fullmatch(re.escape(profile['job']) + r'-[0-9]+', key)):
            raise ValueError('Invalid Python job profile')
    return profiles


def validate_inventories(profiles, inventories, context, level):
    profile_set(profiles, level)
    if set(inventories) != set(profiles):
        raise ValueError('Missing or unexpected Python matrix evidence')
    for key, profile in profiles.items():
        item = inventories[key]
        if (item.get('schema') != 1 or item.get('context') != context
                or item.get('id') != key or item.get('job') != profile['job']
                or item.get('profile') != profile['profile']):
            raise ValueError('Python evidence identity/context mismatch: ' + key)
        packages(item.get('packages'))


def collect(directory, expected, validation):
    level = validation['level']
    profiles = {key: value for key, value in expected.items()
                if level != 'L1' and (level == 'L3' or value['job'] not in REGRESSION)}
    directory = Path(directory)
    inventories = {p.stem: json.loads(p.read_text()) for p in directory.glob('*.json')}
    validate_inventories(profiles, inventories, validation['context'], level)
    validation.update(python_profiles=profiles, python_inventories=inventories)
    return validation


def verify(directory, expected_hash):
    out = Path(directory)
    if not re.fullmatch(r'[0-9a-f]{64}', expected_hash or '') or file_hash(out / 'validation.json') != expected_hash:
        raise ValueError('Regression evidence differs from successful validation job')
    candidate = json.loads((out / 'candidate.json').read_text())
    validation = json.loads((out / 'validation.json').read_text())
    context = execution_context(candidate['sha'])
    if (candidate['context'] != context or validation.get('context') != context
            or validation.get('sha') != candidate['sha'] or validation.get('level') != 'L3'
            or validation.get('result') != 'success' or validation.get('schema') != 2):
        raise ValueError('Regression Python evidence source/profile/context mismatch')
    validation_gate('L3', candidate['sha'], candidate['sha'], validation['jobs'])
    profiles, inventories = validation.get('python_profiles', {}), validation.get('python_inventories', {})
    validate_inventories(profiles, inventories, context, 'L3')
    if file_hash(out / 'runtime-python.json') != candidate.get('runtime_python_sha256'):
        raise ValueError('Runtime Python inventory identity mismatch')
    runtime = packages(json.loads((out / 'runtime-python.json').read_text()))
    for key, profile in profiles.items():
        installed = packages(inventories[key]['packages'])
        # Every production distribution, including pip/setuptools/wheel, must
        # match. Only documented absent Kerberos extras are optional in base
        # jobs; if present there, their versions must match too. Test-only extras
        # (pytest etc.) do not have to be installed in the production container.
        missing = runtime.keys() - installed.keys()
        allowed_missing = KERBEROS_ONLY if profile['profile'] == 'base' else set()
        different = {name for name in runtime.keys() & installed.keys() if runtime[name] != installed[name]}
        if missing - allowed_missing or different:
            raise ValueError(f'Python runtime parity failed in {key}: '
                             f'missing={sorted(missing - allowed_missing)}, different={sorted(different)}')
    return expected_hash


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['capture', 'verify'])
    parser.add_argument('--sha')
    parser.add_argument('--job', choices=ROLES)
    parser.add_argument('--index', type=int, default=0)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--expected-hash')
    args = parser.parse_args()
    if args.command == 'verify':
        verify(args.directory, args.expected_hash)
    else:
        key = f'{args.job}-{args.index}'
        rows = sorted([{'name': d.metadata['Name'], 'version': d.version}
                       for d in importlib.metadata.distributions()], key=lambda d: d['name'].lower())
        packages(rows)
        evidence = dict(schema=1, context=execution_context(args.sha), id=key,
                        job=args.job, profile=ROLES[args.job], packages=rows)
        args.directory.mkdir(parents=True, exist_ok=True)
        (args.directory / (key + '.json')).write_text(json.dumps(evidence, indent=2) + '\n')
