#!/usr/bin/env python3
"""Validate and seal scanner evidence for the exact release candidate.

Hashes bind job artifacts, not the trustworthiness of a PR-controlled workflow.
The executor must enforce the independent release policy and job provenance.
"""
import json
from datetime import datetime
from pathlib import Path
import sys

from active24_ci import execution_context, file_hash

FILES = ('image-scan.json', 'frontend-scan.json', 'scanner-version.json',
         'image-sbom.cdx.json', 'frontend-sbom.cdx.json', 'production-scan.json', 'scan-execution.json')


def validate_reports(out, candidate):
    out = Path(out)
    version = json.loads((out / 'scanner-version.json').read_text())
    db = version.get('VulnerabilityDB', {})
    if not version.get('Version') or db.get('Version') != 2:
        raise ValueError('Missing scanner or vulnerability database version')
    for key in ('UpdatedAt', 'NextUpdate', 'DownloadedAt'):
        timestamp = datetime.fromisoformat(db.get(key, '').replace('Z', '+00:00'))
        if timestamp.tzinfo is None or timestamp.year < 2020:
            raise ValueError('Missing/invalid vulnerability database timestamp')
    from active24_risk import freshness
    from datetime import timezone
    freshness(version, json.loads((out / 'scan-execution.json').read_text()), datetime.now(timezone.utc))
    reports = {}
    for name, kinds in [('frontend-scan.json', {'npm'}), ('image-scan.json', {'debian', 'python-pkg'}),
                        ('production-scan.json', {'debian', 'python-pkg'})]:
        report = json.loads((out / name).read_text())
        results = report.get('Results')
        if (report.get('SchemaVersion') != 2 or report.get('Trivy', {}).get('Version') != version['Version']
                or not isinstance(results, list) or not kinds.issubset({r.get('Type') for r in results})):
            raise ValueError('Missing/inconsistent scanner coverage: ' + name)
        for result in results:
            if result.get('Type') not in kinds:
                raise ValueError('Unclassified scanner result; assess origin before release')
            if result.get('Type') in kinds:
                packages = result.get('Packages')
                expected_class = 'os-pkgs' if result['Type'] == 'debian' else 'lang-pkgs'
                if (result.get('Class') != expected_class or not result.get('Target')
                        or not isinstance(packages, list) or not packages
                        or any(not p.get('Name') or not p.get('Version') for p in packages)):
                    raise ValueError('Empty/incomplete package coverage: ' + name)
            for vulnerability in result.get('Vulnerabilities') or []:
                if (not vulnerability.get('VulnerabilityID') or not vulnerability.get('PkgName')
                        or not vulnerability.get('InstalledVersion')
                        or vulnerability.get('Severity') not in {'UNKNOWN', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'}):
                    raise ValueError('Malformed vulnerability record: ' + name)
        if name == 'image-scan.json':
            if (report.get('ArtifactType') != 'container_image' or report.get('ArtifactName') != candidate['image_id']
                    or report.get('Metadata', {}).get('ImageID') != candidate['image_id']):
                raise ValueError('Scanner inspected another image')
        elif name == 'production-scan.json':
            from active24_risk import BASELINE
            if (report.get('ArtifactType') != 'container_image' or report.get('ArtifactName') != BASELINE
                    or BASELINE not in report.get('Metadata', {}).get('RepoDigests', [])
                    or report['Metadata'].get('ImageConfig', {}).get('architecture') != 'amd64'
                    or report['Metadata'].get('ImageConfig', {}).get('os') != 'linux'):
                raise ValueError('Scanner inspected another production baseline/platform')
        elif report.get('ArtifactType') != 'filesystem' or report.get('ArtifactName') != 'frontend/package-lock.json':
            raise ValueError('Scanner inspected another frontend lockfile')
        reports[name] = report
    for name in ('image-sbom.cdx.json', 'frontend-sbom.cdx.json'):
        sbom = json.loads((out / name).read_text())
        expected = candidate['image_id'] if name.startswith('image-') else 'frontend/package-lock.json'
        if (sbom.get('bomFormat') != 'CycloneDX' or not sbom.get('components')
                or sbom.get('metadata', {}).get('component', {}).get('name') != expected):
            raise ValueError('Missing or foreign SBOM inventory: ' + name)
    return version


def seal(out, lockfile=Path('frontend/package-lock.json')):
    out = Path(out)
    candidate = json.loads((out / 'candidate.json').read_text())
    if candidate['context'] != execution_context(candidate['sha']):
        raise ValueError('Scanner context differs from candidate')
    if file_hash(lockfile) != candidate['inputs']['frontend/package-lock.json']:
        raise ValueError('Frontend lockfile differs from candidate source')
    version = validate_reports(out, candidate)
    evidence = {'schema': 2, 'context': candidate['context'], 'image_id': candidate['image_id'],
                'candidate_sha256': file_hash(out / 'candidate.json'),
                'archive_sha256': candidate['archive_sha256'], 'scanner': version,
                'frontend_sha256': file_hash(lockfile), 'files': {p: file_hash(out / p) for p in FILES}}
    (out / 'security-evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')


def verify(out, candidate, expected_hash):
    out = Path(out)
    if not expected_hash or file_hash(out / 'security-evidence.json') != expected_hash:
        raise ValueError('Security evidence differs from successful candidate job')
    evidence = json.loads((out / 'security-evidence.json').read_text())
    if (evidence.get('schema') != 2 or evidence.get('context') != execution_context(candidate['sha'])
            or evidence.get('candidate_sha256') != file_hash(out / 'candidate.json')
            or evidence.get('image_id') != candidate['image_id']
            or evidence.get('archive_sha256') != candidate['archive_sha256']
            or evidence.get('frontend_sha256') != candidate['inputs']['frontend/package-lock.json']
            or evidence.get('files') != {p: file_hash(out / p) for p in FILES}
            or evidence.get('scanner') != validate_reports(out, candidate)):
        raise ValueError('Security evidence identity/integrity mismatch')


if __name__ == '__main__':
    seal(sys.argv[1])
