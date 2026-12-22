#!/usr/bin/env python3
"""Portable ACTIVE24 change policy, fail-closed gates and artifact identity checks.

No GitHub API or third-party Python packages are needed. Workflow adapters pass
explicit revisions/results; the same commands can be used by another executor.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = 'norman67cz/ultimate-ca-manager'
IMAGE = f'ghcr.io/{REPOSITORY}-active24'
SHA = re.compile(r'[0-9a-f]{40}\Z')
DIGEST = re.compile(r'sha256:[0-9a-f]{64}\Z')
TAG = re.compile(r'active24-v[0-9]+\.[0-9]+\.[0-9]+\Z')
STANDARD = {'lint', 'security', 'test-backend', 'test-backend-postgres',
            'test-optional-backends', 'test-helm', 'test-frontend', 'test-e2e', 'build-test'}
REGRESSION = {'test-backend-faults', 'test-backend-sequential',
              'test-backend-postgres-app', 'test-ha-bench', 'build-test-fips'}
COMMON = {'scope', 'documentation', 'metadata'}
# G06.07d: exact upstream commit -> immutable upstream release commit.
# Each entry needs owner review before integration.
UPSTREAM_ATTRIBUTION_EXCEPTIONS = {
    'f8015e7f54d6954a2829341632ecac0ae680d7a0': '0f65a102ed5497fa3274155953c129bb1b76411e',
}
# These documents are executable specifications consumed by upstream tests.
# Route them through that existing suite, rather than duplicating its assertions.
TESTED_DOCS = {'CHANGELOG.md', 'docs/LOG_ROTATION.md', 'docs/HSM_DOCKER.md',
               'docs/HA.md', 'docs/ADMIN_GUIDE.md', 'docs/API_REFERENCE.md', 'docs/README.md'}


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def classify(paths, *, full=False, branch='', modes=None):
    """Unknown paths / empty diffs fail towards full coverage, never towards docs."""
    if full or any(word in branch.lower() for word in ('upstream', 'upgrade', 'sync')):
        return 'L3'
    if not paths:
        return 'L3'
    if any(p.startswith('/') or any(part in {'', '.', '..'} for part in p.split('/')) for p in paths):
        return 'L3'
    def prose(p):
        return (p.startswith('docs/') and p.endswith('.md')
                and p not in TESTED_DOCS and not p.startswith('docs/installation/')
                and not re.search(r'security|policy|policies|ruleset|codeowners|(^|[/_.-])(ci|agents)([/_.-]|$)', p, re.I))
    if modes is not None and any(prose(p) and modes.get(p) != '100644' for p in paths):
        return 'L3'
    if all(prose(p) for p in paths):
        return 'L1'
    risk = re.compile(r'auth|webauthn|fido|login|session|totp|ldap|permission|rbac|2fa|mfa|csrf|token|credential|'
                      r'policy|policies|crypto|certificate|(^|[/_.-])ca([/_.-]|$)|'
                      r'backup|restore|migration|database|scheduler|lock|secret|security', re.I)
    for path in paths:
        if prose(path):
            continue
        if (risk.search(path) or path in {'frontend/src/services/apiClient.js', 'frontend/src/pages/AccountPage.jsx'}
                or path.startswith('backend/services/acme/dns_providers/')):
            return 'L3'
        # Deliberately small allowlist: infrastructure/config/dependency changes
        # and unfamiliar application paths always receive the complete suite.
        if not (path.startswith('frontend/src/') or path.startswith('backend/tests/')):
            return 'L3'
    return 'L2'


def validation_gate(level, sha, actual_sha, results):
    if level not in {'L1', 'L2', 'L3'} or not SHA.fullmatch(sha) or sha != actual_sha:
        raise ValueError('invalid validation profile or revision mismatch')
    expected = COMMON | (STANDARD if level != 'L1' else set()) | (REGRESSION if level == 'L3' else set())
    if set(results) != COMMON | STANDARD | REGRESSION:
        raise ValueError('missing or unexpected validation job')
    for name, result in results.items():
        status = result.get('result') if isinstance(result, dict) else result
        if status != ('success' if name in expected else 'skipped'):
            raise ValueError(f'{name}: unexpected result {status!r} for {level}')
    return {'schema': 2, 'sha': sha, 'level': level, 'result': 'success', 'jobs': results,
            'context': execution_context(sha)}


def release_gate(sha, results, regression_sha, regression_level, smoke_sha, smoke_image, image_id):
    if not SHA.fullmatch(sha) or not DIGEST.fullmatch(image_id):
        raise ValueError('invalid release identity')
    if set(results) != {'policy', 'regression', 'candidate', 'smoke'}:
        raise ValueError('missing or unexpected release job')
    if any((v.get('result') if isinstance(v, dict) else v) != 'success' for v in results.values()):
        raise ValueError('all release prerequisites must succeed')
    context = execution_context(sha)
    for job in ('regression', 'candidate', 'smoke'):
        value = results[job]
        if not isinstance(value, dict) or json.loads(value.get('outputs', {}).get('context', 'null')) != context:
            raise ValueError('release prerequisite belongs to a different run, attempt or policy revision')
    if not re.fullmatch(r'[0-9a-f]{64}', results['candidate'].get('outputs', {}).get('scan_sha', '')):
        raise ValueError('missing or invalid security evidence digest')
    validation_sha = results['regression'].get('outputs', {}).get('validation_sha', '')
    if (not re.fullmatch(r'[0-9a-f]{64}', validation_sha or '')
            or results['candidate'].get('outputs', {}).get('validation_sha') != validation_sha):
        raise ValueError('missing or mismatched Python regression evidence digest')
    if regression_sha != sha or smoke_sha != sha or regression_level != 'L3' or smoke_image != image_id:
        raise ValueError('release evidence belongs to a different source/profile/image')
    return {'schema': 2, 'sha': sha, 'image_id': image_id, 'result': 'success', 'jobs': results,
            'context': context}


def publication_policy(repository, event, ref, sha, main_sha, requested):
    if repository != REPOSITORY or not SHA.fullmatch(sha):
        raise ValueError('wrong repository or revision')
    if event not in {'push', 'workflow_dispatch'}:
        raise ValueError('publication cannot originate from a PR or another event')
    if requested:
        if not ref.startswith('refs/tags/') or not TAG.fullmatch(ref.removeprefix('refs/tags/')):
            raise ValueError('publication requires an ACTIVE24 stable release tag')
        if sha != main_sha:
            raise ValueError('release tag must point to the current approved main revision')
    return requested


def release_version_matches(tag, application_version):
    if not TAG.fullmatch(tag) or tag.removeprefix('active24-v').split('.')[:2] != application_version.strip().split('.')[:2]:
        raise ValueError('ACTIVE24 tag does not match the application release line')


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def execution_context(sha):
    if not SHA.fullmatch(sha):
        raise ValueError('invalid source SHA')
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return {'repository': REPOSITORY, 'sha': sha, 'run_id': 'local',
                'run_attempt': '1', 'workflow_sha': sha}
    values = {k: os.environ.get(v, '') for k, v in {
        'repository': 'GITHUB_REPOSITORY', 'run_id': 'GITHUB_RUN_ID',
        'run_attempt': 'GITHUB_RUN_ATTEMPT', 'workflow_sha': 'GITHUB_WORKFLOW_SHA'}.items()}
    if (values['repository'] != REPOSITORY or not values['run_id'].isdigit()
            or values['run_attempt'] != '1' or not SHA.fullmatch(values['workflow_sha'])):
        raise ValueError('invalid execution context; reruns require a new complete workflow run')
    return {**values, 'sha': sha}


def verify_artifact(directory, sha, expected_image='', expected_archive=''):
    directory = Path(directory)
    data = json.loads((directory / 'candidate.json').read_text())
    if data.get('schema') != 2 or data.get('sha') != sha or not SHA.fullmatch(sha):
        raise ValueError('candidate source mismatch')
    if data.get('context') != execution_context(sha):
        raise ValueError('candidate belongs to another run, attempt or policy revision')
    if not DIGEST.fullmatch(data.get('image_id', '')):
        raise ValueError('invalid candidate image ID')
    if data.get('archive_sha256') != file_hash(directory / 'image.tar'):
        raise ValueError('candidate archive checksum mismatch')
    for field, name in [('runtime_python_sha256', 'runtime-python.json'), ('build_metadata_sha256', 'build-metadata.json')]:
        if field in data and data[field] != file_hash(directory / name):
            raise ValueError('candidate dependency evidence checksum mismatch')
    if expected_image and data['image_id'] != expected_image:
        raise ValueError('candidate image differs from build output')
    if expected_archive and data['archive_sha256'] != expected_archive:
        raise ValueError('candidate archive differs from build output')
    from active24_oci import archive_identity
    oci = archive_identity(directory / 'image.tar')
    if data.get('oci') != oci:
        raise ValueError('candidate OCI graph differs from its evidence')
    if data['image_id'] not in {oci['config_digest'], oci['manifest_digest'], *oci['index_digests']}:
        raise ValueError('daemon image ID does not belong to the verified OCI graph')
    return data


def verify_registry_manifest(manifest, image_id, resolve):
    """Support both a single OCI manifest and an index containing attestations."""
    if not DIGEST.fullmatch(image_id):
        raise ValueError('invalid expected image identity')
    if 'manifests' in manifest:
        images = [item for item in manifest['manifests']
                  if item.get('platform', {}).get('os') == 'linux'
                  and item.get('platform', {}).get('architecture') == 'amd64']
        if len(images) != 1 or not DIGEST.fullmatch(images[0].get('digest', '')):
            raise ValueError('published index does not identify exactly one amd64 image')
        manifest = resolve(images[0]['digest'])
    if manifest.get('config', {}).get('digest') != image_id:
        raise ValueError('published configuration differs from the tested image')


def registry_identity(reference, candidate):
    """Verify registry bytes against the archive before promotion, and afterwards."""
    def raw(ref, expected=None):
        value = subprocess.check_output(['docker', 'buildx', 'imagetools', 'inspect', '--raw', ref])
        variants = [value, value[:-1]] if value.endswith(b'\n') else [value]
        if expected and not any('sha256:' + hashlib.sha256(v).hexdigest() == expected for v in variants):
            raise ValueError('Registry manifest bytes differ from the verified archive')
        return json.loads(value)
    digest = subprocess.check_output(['docker', 'buildx', 'imagetools', 'inspect',
                                     '--format', '{{.Manifest.Digest}}', reference], text=True).strip()
    if digest != candidate['oci']['root_digest']:
        raise ValueError('Registry root differs from tested candidate')
    manifest = raw(reference, digest)
    repository = reference.rsplit(':', 1)[0]
    verify_registry_manifest(manifest, candidate['oci']['config_digest'],
                             lambda d: raw(repository + '@' + d, d))
    return {'reference': reference, 'root_digest': digest, 'context': candidate['context'],
            'manifest_digest': candidate['oci']['manifest_digest'],
            'config_digest': candidate['oci']['config_digest']}


def check_docs(paths):
    """Repository has no Markdown linter config: check structure and local links.

    Do not execute Markdown or make HTTP requests to links supplied by a PR.
    Existing prose is not reflowed; archived audit is preserved verbatim.
    """
    problems = []
    for name in paths:
        path = ROOT / name
        if path.suffix != '.md' or not path.is_file():
            continue
        text = path.read_text(encoding='utf-8')
        if '\x00' in text or not text.endswith('\n'):
            problems.append(f'{name}: invalid text or missing final newline')
        fence = None
        for number, line in enumerate(text.splitlines(), 1):
            match = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
            if match:
                marker = match[1]
                if fence is None:
                    fence = marker
                elif marker[0] == fence[0] and len(marker) >= len(fence):
                    fence = None
                continue
            if fence:
                continue
            for target in re.findall(r'(?<!!)\[[^\]]+\]\(([^\s)]+)(?:\s+"[^"]*")?\)', line):
                url = urlsplit(target.strip('<>'))
                if url.scheme or url.netloc or not url.path or url.path.startswith('/'):
                    continue
                resolved = (path.parent / unquote(url.path)).resolve()
                if not resolved.is_relative_to(ROOT) or not resolved.exists():
                    problems.append(f'{name}:{number}: missing/escaping local link {target}')
        if fence:
            problems.append(f'{name}: unclosed code fence')
    if problems:
        raise ValueError('\n'.join(problems))


def check_attribution(base, head):
    for revision in (base, head):
        if not SHA.fullmatch(revision):
            raise ValueError('attribution requires full commit SHAs')
        git('cat-file', '-e', f'{revision}^{{commit}}')
    forbidden = ['cursoragent@cursor.com', '223556219+Copilot@users.noreply.github.com',
                 'noreply@anthropic.com', '50341347+claude@users.noreply.github.com',
                 '198982749+github-actions[bot]@users.noreply.github.com']
    pattern = re.compile(r'^Co-authored-by:.*(?:' + '|'.join(map(re.escape, forbidden)) + ')', re.I | re.M)
    exceptions = []
    for commit in git('rev-list', f'{base}..{head}').splitlines():
        if not pattern.search(git('log', '-1', '--format=%B', commit)):
            continue
        upstream = UPSTREAM_ATTRIBUTION_EXCEPTIONS.get(commit)
        if upstream is None:
            raise ValueError(f'bot attribution in commit {commit}')
        try:
            if (not SHA.fullmatch(upstream)
                    or git('--no-replace-objects', 'cat-file', '-t', upstream) != 'commit'):
                raise ValueError(f'invalid upstream attribution exception for commit {commit}')
            git('--no-replace-objects', 'merge-base', '--is-ancestor', commit, upstream)
        except subprocess.CalledProcessError as error:
            raise ValueError(f'unproven upstream attribution exception for commit {commit}') from error
        exceptions.append({'commit': commit, 'upstream_commit': upstream})
    return exceptions


def attribution_evidence(event, sha, base='', head='', ref=''):
    if event == 'push' or (event == 'workflow_dispatch' and ref.startswith('refs/tags/active24-v')):
        if not SHA.fullmatch(sha):
            raise ValueError('release attribution requires a full SHA')
        # Exclude the current tag by starting at its first parent. Missing previous
        # release history fails closed; initial bootstrapping needs explicit review.
        tag = git('describe', '--tags', '--abbrev=0', '--match', 'active24-v[0-9]*', sha + '^')
        if not TAG.fullmatch(tag):
            raise ValueError('invalid previous ACTIVE24 release tag')
        base, head = git('rev-parse', tag + '^{commit}'), sha
    elif event != 'pull_request':
        return {'result': 'not_applicable', 'reason': 'No PR or release commit range', 'event': event}
    return {'result': 'success', 'base': base, 'head': head, 'event': event,
            'upstream_exceptions': check_attribution(base, head)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'docs', 'attribution', 'validation-gate',
                                          'release-gate', 'policy', 'verify'])
    parser.add_argument('--base', default='')
    parser.add_argument('--head', default='')
    parser.add_argument('--sha', default='')
    parser.add_argument('--branch', default='')
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--python-inventories', type=Path)
    parser.add_argument('--image-id', default='')
    parser.add_argument('--archive-sha', default='')
    parser.add_argument('--regression-sha', default='')
    parser.add_argument('--regression-level', default='')
    parser.add_argument('--smoke-sha', default='')
    parser.add_argument('--smoke-image', default='')
    parser.add_argument('--repository', default='')
    parser.add_argument('--event', default='')
    parser.add_argument('--ref', default='')
    parser.add_argument('--main-sha', default='')
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    if args.command == 'plan':
        if not SHA.fullmatch(args.sha) or git('rev-parse', 'HEAD') != args.sha:
            raise ValueError('checkout does not match planned source SHA')
        paths = []
        if args.base and args.head:
            if not SHA.fullmatch(args.base) or not SHA.fullmatch(args.head):
                raise ValueError('diff requires full SHAs')
            paths = git('diff', '--name-only', '-z', '--no-renames', f'{args.base}...{args.head}').split('\0')
            paths = [p for p in paths if p]
        modes = {}
        for revision in filter(None, [args.base, args.sha]):
            for entry in git('ls-tree', '-r', '-z', revision).split('\0'):
                if entry:
                    meta, path = entry.split('\t', 1)
                    # Preserve a non-regular old mode too: link/executable -> prose
                    # is a type change, even if the resulting file is 100644.
                    if modes.get(path, '100644') == '100644':
                        modes[path] = meta.split()[0]
        result = {'schema': 1, 'sha': args.sha, 'level': classify(paths, full=args.full, branch=args.branch, modes=modes),
                  'paths': paths, 'base': args.base, 'head': args.head}
    elif args.command == 'docs':
        check_docs(json.loads(args.plan.read_text())['paths'])
        result = {'result': 'success', 'markdown_linter': 'repository structural/local-link checks'}
    elif args.command == 'attribution':
        result = attribution_evidence(args.event or 'pull_request', args.sha, args.base, args.head, args.ref)
    elif args.command == 'validation-gate':
        plan = json.loads(args.plan.read_text())
        result = validation_gate(plan['level'], plan['sha'], git('rev-parse', 'HEAD'), json.loads(args.results.read_text()))
        from active24_python import collect
        result = collect(args.python_inventories, json.loads(os.environ['PYTHON_PROFILES']), result)
    elif args.command == 'release-gate':
        result = release_gate(args.sha, json.loads(args.results.read_text()), args.regression_sha,
                              args.regression_level, args.smoke_sha, args.smoke_image, args.image_id)
    elif args.command == 'policy':
        result = {'publish': publication_policy(args.repository, args.event, args.ref,
                                                args.sha, args.main_sha, args.publish)}
        if args.publish:
            release_version_matches(args.ref.removeprefix('refs/tags/'), (ROOT / 'VERSION').read_text())
    else:
        result = verify_artifact(args.directory, args.sha, args.image_id, args.archive_sha)
    encoded = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(encoded)
    else:
        print(encoded, end='')


if __name__ == '__main__':
    main()
