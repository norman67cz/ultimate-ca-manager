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
                and p not in {'docs/LOG_ROTATION.md'}
                and not re.search(r'security|policy|policies|ruleset|codeowners|(^|[/_.-])(ci|agents)([/_.-]|$)', p, re.I)) or p == 'CHANGELOG.md'
    if modes is not None and any(prose(p) and modes.get(p) != '100644' for p in paths):
        return 'L3'
    if all(prose(p) for p in paths):
        return 'L1'
    risk = re.compile(r'auth|webauthn|fido|login|session|totp|ldap|permission|rbac|'
                      r'policy|policies|crypto|certificate|(^|[/_.-])ca([/_.-]|$)|'
                      r'backup|restore|migration|database|scheduler|lock|secret|security', re.I)
    for path in paths:
        if prose(path):
            continue
        if risk.search(path):
            return 'L3'
        # Deliberately small allowlist: infrastructure/config/dependency changes
        # and unfamiliar application paths always receive the complete suite.
        if not (path.startswith('frontend/src/') or path.startswith('backend/tests/')
                or path.startswith('backend/services/acme/dns_providers/')):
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
    for commit in git('rev-list', f'{base}..{head}').splitlines():
        if pattern.search(git('log', '-1', '--format=%B', commit)):
            raise ValueError(f'bot attribution in commit {commit}')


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
                    modes[path] = meta.split()[0]
        result = {'schema': 1, 'sha': args.sha, 'level': classify(paths, full=args.full, branch=args.branch, modes=modes),
                  'paths': paths, 'base': args.base, 'head': args.head}
    elif args.command == 'docs':
        check_docs(json.loads(args.plan.read_text())['paths'])
        result = {'result': 'success', 'markdown_linter': 'repository structural/local-link checks'}
    elif args.command == 'attribution':
        check_attribution(args.base, args.head)
        result = {'result': 'success'}
    elif args.command == 'validation-gate':
        plan = json.loads(args.plan.read_text())
        result = validation_gate(plan['level'], plan['sha'], git('rev-parse', 'HEAD'), json.loads(args.results.read_text()))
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
