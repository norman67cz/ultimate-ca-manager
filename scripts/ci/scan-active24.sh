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
# Explicit release policy: HIGH/CRITICAL vulnerabilities block, including unfixed.
"$trivy" "${scanner_args[@]}" fs --skip-db-update --scanners vuln --pkg-types library --include-dev-deps --ignorefile /dev/null --ignore-unfixed=false --severity HIGH,CRITICAL --exit-code 1 \
  --list-all-pkgs --format json --output "$out/frontend-scan.json" frontend/package-lock.json
"$trivy" "${scanner_args[@]}" image --skip-db-update --scanners vuln --pkg-types os,library --ignorefile /dev/null --ignore-unfixed=false --image-src docker --severity HIGH,CRITICAL --exit-code 1 \
  --list-all-pkgs --format json --output "$out/image-scan.json" "$image"
# Exit zero is insufficient: validate identity, coverage, DB and evidence integrity.
python3 scripts/ci/active24_scan.py "$out"
date -u +%Y-%m-%dT%H:%M:%SZ > "$out/scan-completed-at.txt"
