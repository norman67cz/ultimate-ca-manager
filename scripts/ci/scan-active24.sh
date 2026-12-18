#!/usr/bin/env bash
# Supply TRIVY explicitly or on PATH; installation belongs to the executor.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:?candidate directory required}
trivy=${TRIVY:-trivy}
# Untrusted repository config and inherited scanner filters are not release policy.
while IFS= read -r name; do unset "$name"; done < <(compgen -v TRIVY_ || true)
scanner_work=$(mktemp -d)
trap 'rm -rf "$scanner_work"' EXIT
printf '{}\n' > "$scanner_work/config.json"
scanner_args=(--config "$scanner_work/config.json" --cache-dir "$scanner_work/cache")
image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$out/candidate.json")
# Download once; all reports in this candidate use that same database.
"$trivy" "${scanner_args[@]}" image --download-db-only
"$trivy" "${scanner_args[@]}" version --format json > "$out/scanner-version.json"
"$trivy" "${scanner_args[@]}" image --skip-db-update --image-src docker --format cyclonedx --output "$out/image-sbom.cdx.json" "$image"
"$trivy" "${scanner_args[@]}" fs --skip-db-update --scanners vuln --include-dev-deps --format cyclonedx --output "$out/frontend-sbom.cdx.json" frontend/package-lock.json
# Collect complete unchanged reports first; risk decisions are evaluated by the protected gate.
baseline=$(python3 -c 'import sys; sys.path.insert(0,"scripts/ci"); from active24_risk import BASELINE; print(BASELINE)')
db_before=$(sha256sum "$scanner_work/cache/db/trivy.db" | cut -d' ' -f1)
started_at=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
"$trivy" "${scanner_args[@]}" fs --skip-db-update --scanners vuln --pkg-types library --include-dev-deps --ignorefile /dev/null --ignore-unfixed=false --exit-code 0 \
  --list-all-pkgs --format json --output "$out/frontend-scan.json" frontend/package-lock.json
"$trivy" "${scanner_args[@]}" image --skip-db-update --scanners vuln --pkg-types os,library --ignorefile /dev/null --ignore-unfixed=false --image-src docker --exit-code 0 \
  --list-all-pkgs --format json --output "$out/image-scan.json" "$image"
"$trivy" "${scanner_args[@]}" image --skip-db-update --scanners vuln --pkg-types os,library --ignorefile /dev/null --ignore-unfixed=false --image-src remote --platform linux/amd64 --exit-code 0 \
  --list-all-pkgs --format json --output "$out/production-scan.json" "$baseline"
python3 - "$out" "$scanner_work/cache/db/trivy.db" "$db_before" "$started_at" "$baseline" <<'PYSCAN'
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
Path(sys.argv[1], 'scan-execution.json').write_text(json.dumps(dict(
    db_before=sys.argv[3], db_after=hashlib.sha256(Path(sys.argv[2]).read_bytes()).hexdigest(),
    started_at=sys.argv[4], completed_at=datetime.now(timezone.utc).isoformat(),
    baseline=sys.argv[5], platform='linux/amd64'),indent=2)+'\n')
PYSCAN
# Exit zero is insufficient: validate identity, coverage, DB and evidence integrity.
python3 scripts/ci/active24_scan.py "$out"
date -u +%Y-%m-%dT%H:%M:%SZ > "$out/scan-completed-at.txt"
