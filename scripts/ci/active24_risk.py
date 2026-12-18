#!/usr/bin/env python3
"""R01–R10 evaluation of unchanged Trivy evidence; no automatic risk approvals.

GitHub authenticates the owner through the existing protected environment review.
The owner supplies a JSON decision bundle as that review's comment, after scanning.
The accepted SEC-02 owner-only policy review remains the trust boundary.
"""
import argparse
import hashlib
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

from active24_ci import execution_context, file_hash

OWNER = 'norman67cz'
ENVIRONMENT = 'active24-production'
# Immutable linux/amd64 production 3.8.3 manifest, not a mutable release tag.
BASELINE = ('ghcr.io/norman67cz/ultimate-ca-manager-active24@sha256:'
            '3cb285eecbff7df98ec2e796b551c6bbc755f5dc2b2e5a9de7dde22dc2dc1fed')
REPORTS = ('image-scan.json', 'frontend-scan.json')

# Owner-reviewed 2026-12-18: exactly the 19 UNKNOWN occurrences shared with 3.8.3.
# Decision fingerprints only: no scanner filtering, severity changes or report rewriting.
REVIEWED_UNKNOWN = frozenset({
    '343abae744557790ca5fdae881c0c485a7094383ad48787239bc91fe3fd7fbff',
    '42404bf9e773f4420073c29d4d3b3794a479e78744a978045646cf8067d74da2',
    '51866788ffb283cc38bc290d1382fff24622c2a5abbbeb5b7f936cedb0edd7e6',
    '681b074b97e3004bc4ba5baae82a107685ef3f5ef0e2ad9c023e638c768d13fa',
    '8484de0c6d12d2b38d591d3b495c1abfd762f984b1e9be12631bf2cfaf01771a',
    '98feeb578165e67ad9ed9d7146e1d26cb60b19b91f83eb4bc26ee1646fd81f5d',
    '9a47d191bc9a0df6dcd6f054b82e30c6323b68650be7f3cb02754f26535f0ca2',
    '9d869ebd7207fc4d3d91b1bf900e879e09fa5b3efde37c1006614445322d6d64',
    'b29d5cce8341f69a2ebffdb9f353a0ea5f2faf6c8c0548eeafb14ff3dc2cd012',
    'b5ef51e3b84954cb14d5ef5c3d9c11fcd64c68c87ab5a59142f033818724ee96',
    'b766ae5d09ed96a2c8604466e188bb1078bd7a3f71b2997bbe7eb756a19df91d',
    'c426d2ee7617c75757154bd878dba91318e727df4cc13021e8b6d4e352584873',
    'cbeddde5f3e7215aeb8acf44803941a1ff2551017c0b61c79b3a8d45ddd50683',
    'd63bd2c0f6624877bb724838c5af5527f8c4e863eba2cb3e3b1d8f98e138b6b5',
    'd8ad5992a437b87e1b2be11e9b1b809f23e1c21c48d64252049d6d9fed027f95',
    'ec12fe1d3e81407c2ba408ff6486831a0c0f1e99d5ff32349182a42c478ff8ff',
    'f7cd679a4261ecad91662dd6b9327d333312c47994b865c3411e2ac88bad8dbf',
    'feff02902d07b922ab9812dbf4c97a736297a87be2bfa915ffd1ea140c043466',
    'ffa0e0026a0dc4ff6d759414135cc33fb39b095f0b48c0ec333114b304632d72',
})


def unknown_fingerprint(key, value):
    identity = [key[1], 'os-root' if key[1] == 'debian' else key[2], *key[3:], value]
    return hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Timezone required')
    return parsed


def freshness(version, execution, now):
    db = version['VulnerabilityDB']
    updated, downloaded, due = (timestamp(db[k]) for k in ('UpdatedAt', 'DownloadedAt', 'NextUpdate'))
    started, completed = (timestamp(execution[k]) for k in ('started_at', 'completed_at'))
    if not (updated <= downloaded <= started <= completed <= now < due
            and now - updated <= timedelta(hours=24)
            and now - completed <= timedelta(hours=24)):
        raise ValueError('Stale/future database or scan; obtain a new complete scan (maximum 24 hours)')
    if (execution.get('baseline') != BASELINE or execution.get('platform') != 'linux/amd64'
            or not re.fullmatch(r'[0-9a-f]{64}', execution.get('db_before', ''))
            or execution['db_before'] != execution.get('db_after')):
        raise ValueError('Production/candidate comparison did not use the same database and architecture')


def findings(report, filename):
    rows = {}
    for result in report['Results']:
        for v in result.get('Vulnerabilities') or []:
            key = (filename, result['Type'], result['Target'], v['VulnerabilityID'],
                   v['PkgName'], v['InstalledVersion'])
            if not all(isinstance(s, str) and s for s in key):
                raise ValueError('Incomplete vulnerability identity')
            value = {'severity': v['Severity'], 'fixed_version': v.get('FixedVersion', '')}
            if key in rows and rows[key] != value:
                raise ValueError('Ambiguous duplicate vulnerability')
            rows[key] = value
    return rows


def evaluate(out, candidate, bundle, scan_hash, now=None):
    """Pure policy evaluation. Approval authentication is separate in owner_bundle()."""
    out = Path(out)
    now = now or datetime.now(timezone.utc)
    execution = json.loads((out / 'scan-execution.json').read_text())
    freshness(json.loads((out / 'scanner-version.json').read_text()), execution, now)
    if (bundle.get('schema') != 1 or bundle.get('context') != execution_context(candidate['sha'])
            or bundle.get('image_digest') != candidate['oci']['root_digest']
            or bundle.get('scan_sha256') != scan_hash or not isinstance(bundle.get('decisions'), list)):
        raise ValueError('Owner decisions are missing or belong to another image/scan/run')
    source = bundle.get('source_review', {})
    if (source.get('sha') != candidate['sha'] or source.get('upstream_high_critical_analyzed') is not True
            or source.get('active24_proven_high_critical_fixed') is not True
            or source.get('no_unresolved_exploitable_findings') is not True
            or not source.get('evidence_reference')
            or not re.fullmatch(r'[0-9a-f]{64}', source.get('evidence_sha256', ''))):
        raise ValueError('Missing owner source review for upstream B / Active24 C')
    current = {}
    for filename in REPORTS:
        current.update(findings(json.loads((out / filename).read_text()), filename))
    baseline = findings(json.loads((out / 'production-scan.json').read_text()), 'image-scan.json')
    # File paths may move across releases; new versions or increased severity still require review.
    ranks = {'UNKNOWN': 0, 'LOW': 1, 'MEDIUM': 2, 'HIGH': 3, 'CRITICAL': 4}
    previous = {}
    for key, value in baseline.items():
        identity = (key[1], *key[3:])
        previous[identity] = max(previous.get(identity, 0), ranks[value['severity']])
    def inherited_unknown(key, value):
        # OS target includes the image name, whereas library targets identify paths.
        return (key[0] == 'image-scan.json' and unknown_fingerprint(key, value) in REVIEWED_UNKNOWN
                and any(
            (key[1], *key[3:]) == (old[1], *old[3:]) and value == old_value
            and (key[1] == 'debian' or key[2] == old[2])
            for old, old_value in baseline.items()))
    new = {key for key, v in current.items()
           if key[0] == 'frontend-scan.json' or (key[1], *key[3:]) not in previous
           or ranks[v['severity']] > previous[(key[1], *key[3:])]
           or (v['severity'] == 'UNKNOWN' and not inherited_unknown(key, v))}
    decisions = {}
    for record in bundle['decisions']:
        key = tuple(record['finding'])
        if key in decisions or key not in current:
            raise ValueError('Duplicate decision or decision for an absent finding')
        v = current[key]
        if (record.get('scope') != 'public-image' or record.get('severity') != v['severity']
                or record.get('fixed_version') != v['fixed_version']):
            raise ValueError('Decision scope/severity/fix state changed; owner reassessment required')
        evidence = record.get('evidence', {})
        if (not isinstance(evidence.get('reference'), str) or not evidence['reference'].strip()
                or not re.fullmatch(r'[0-9a-f]{64}', evidence.get('sha256', ''))):
            raise ValueError('Missing assessment evidence reference/checksum')
        assessed, expires = timestamp(record['assessed_at']), timestamp(record['expires_at'])
        if not (timestamp(execution['completed_at']) <= assessed <= now < expires):
            raise ValueError('Expired or outdated assessment; no automatic renewal')
        kind, exposure = record.get('kind'), record.get('exposure')
        if exposure in {'exploitable', 'unknown'}:
            raise ValueError('R01/R02: proven exposure or insufficient exposure evidence blocks release')
        if key in new and record.get('new_finding_reviewed') is not True:
            raise ValueError('R06: new/uncomparable finding requires individual owner assessment')
        if kind == 'correction':
            if exposure != 'not_applicable' or record.get('correction_reason') not in {'component_absent', 'proven_fixed', 'scanner_misidentification'}:
                raise ValueError('A low exposure probability is not a scanner correction')
            limit = 30
        elif kind == 'acceptance':
            if (v['severity'] not in {'HIGH', 'CRITICAL'} or exposure != 'low'
                    or record.get('supported_fix') != 'none'):
                raise ValueError('Only documented low risk without supported fix may be accepted')
            limit = 14 if v['severity'] == 'CRITICAL' else 30
        elif kind == 'assessment':
            if v['severity'] not in {'LOW', 'MEDIUM', 'UNKNOWN'} or exposure != 'low':
                raise ValueError('Assessment cannot replace a required risk acceptance')
            limit = 30
        else:
            raise ValueError('Unknown decision kind')
        if expires - assessed > timedelta(days=limit):
            raise ValueError('Decision exceeds maximum validity')
        decisions[key] = record
    # Trivy package CVEs are category A, not findings in UCM source. Its HIGH
    # records remain visible without individual exceptions (owner policy override).
    # Known practical exposure supplied by the assessment above still blocks.
    # Owner explicitly permits UNKNOWN only when unchanged from production.
    # New/uncomparable UNKNOWN requires an individual assessment, never a fallback.
    required = {key for key, v in current.items()
                if v['severity'] == 'CRITICAL' or (v['severity'] == 'UNKNOWN' and key in new)}
    missing = required - decisions.keys()
    if missing:
        raise ValueError(f'{len(missing)} findings lack individual valid owner decisions')
    return {'result': 'success', 'findings': len(current), 'new_or_uncomparable': len(new),
            'corrections': sum(r['kind'] == 'correction' for r in decisions.values()),
            'acceptances': sum(r['kind'] == 'acceptance' for r in decisions.values()),
            'baseline': BASELINE, 'evaluated_at': now.isoformat(),
            'external_findings': [dict(finding=list(key), origin='A', **v,
                new_or_uncomparable=key in new,
                disposition=decisions[key]['kind'] if key in decisions else 'recorded_external_dependency')
                for key, v in sorted(current.items())]}


def owner_bundle(reviews):
    relevant = [r for r in reviews if any(e.get('name') == ENVIRONMENT for e in r.get('environments', []))]
    # Final protected publisher: exactly one owner approval is required in this new run.
    if (len(relevant) != 1 or relevant[0].get('state') != 'approved'
            or relevant[0].get('user', {}).get('login') != OWNER
            or relevant[0].get('user', {}).get('type') != 'User'):
        raise ValueError('R10: one authenticated owner environment approval is required')
    return json.loads(relevant[0]['comment'])


def check(out, scan_hash, *, reviews=None, receipt_hash=None):
    from active24_scan import verify
    out = Path(out)
    candidate = json.loads((out / 'candidate.json').read_text())
    verify(out, candidate, scan_hash)
    receipt = out / 'risk-review.json'
    if reviews is not None:
        review = {'schema': 1, 'context': execution_context(candidate['sha']),
                  'reviews': json.loads(Path(reviews).read_text())}
    else:
        if not receipt_hash or file_hash(receipt) != receipt_hash:
            raise ValueError('Risk review differs from the successful protected gate')
        review = json.loads(receipt.read_text())
    if review.get('schema') != 1 or review.get('context') != execution_context(candidate['sha']):
        raise ValueError('Risk approval belongs to another execution')
    result = evaluate(out, candidate, owner_bundle(review['reviews']), scan_hash)
    (out / 'risk-summary.json').write_text(json.dumps(result, indent=2) + '\n')
    if reviews is not None:
        receipt.write_text(json.dumps(review, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--scan-hash', required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--reviews')
    group.add_argument('--receipt-hash')
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.directory, args.scan_hash, reviews=args.reviews, receipt_hash=args.receipt_hash)))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        # Never emit the review JSON or private assessment details.
        message = f'@{OWNER}: security decision invalid/expired or missing; release blocked: {exc}'
        print(message, file=sys.stderr)
        if os.environ.get('GITHUB_ACTIONS') == 'true':
            print('::error title=ACTIVE24 risk review required::Security evidence rejected; owner reassessment required')
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
