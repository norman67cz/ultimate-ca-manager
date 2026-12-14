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
"$trivy" "${scanner_args[@]}" --version > "$out/scanner-version.txt"
"$trivy" "${scanner_args[@]}" image --image-src docker --format cyclonedx --output "$out/image-sbom.cdx.json" "$image"
"$trivy" "${scanner_args[@]}" fs --scanners vuln --include-dev-deps --format cyclonedx --output "$out/frontend-sbom.cdx.json" frontend/package-lock.json
# Explicit release policy: HIGH/CRITICAL vulnerabilities block, including unfixed.
"$trivy" "${scanner_args[@]}" fs --scanners vuln --pkg-types library --include-dev-deps --ignorefile /dev/null --ignore-unfixed=false --severity HIGH,CRITICAL --exit-code 1 \
  --format json --output "$out/frontend-scan.json" frontend/package-lock.json
"$trivy" "${scanner_args[@]}" image --scanners vuln --pkg-types os,library --ignorefile /dev/null --ignore-unfixed=false --image-src docker --severity HIGH,CRITICAL --exit-code 1 \
  --format json --output "$out/image-scan.json" "$image"
# A successful process without usable coverage is not a successful scan.
python3 - "$out" <<'PY'
import json, sys
from pathlib import Path
for name, kinds in [('frontend-scan.json', {'npm'}), ('image-scan.json', {'debian', 'python-pkg'})]:
    report = json.loads((Path(sys.argv[1]) / name).read_text())
    results = report.get('Results')
    if not isinstance(results, list) or not kinds.issubset({r.get('Type') for r in results}):
        raise SystemExit('Missing required scanner coverage: ' + name)
    if any(v.get('Severity') in {'HIGH', 'CRITICAL'} for r in results for v in r.get('Vulnerabilities', [])):
        raise SystemExit('Blocking vulnerability in scanner output: ' + name)
PY
date -u +%Y-%m-%dT%H:%M:%SZ > "$out/scan-completed-at.txt"
