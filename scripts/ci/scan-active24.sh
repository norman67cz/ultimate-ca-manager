#!/usr/bin/env bash
# Supply TRIVY explicitly or on PATH; installation belongs to the executor.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:?candidate directory required}
trivy=${TRIVY:-trivy}
image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$out/candidate.json")
"$trivy" --version > "$out/scanner-version.txt"
"$trivy" image --image-src docker --format cyclonedx --output "$out/image-sbom.cdx.json" "$image"
"$trivy" fs --format cyclonedx --output "$out/frontend-sbom.cdx.json" frontend/package-lock.json
# Explicit release policy: HIGH/CRITICAL vulnerabilities block, including unfixed.
"$trivy" image --image-src docker --severity HIGH,CRITICAL --exit-code 1 \
  --format json --output "$out/image-scan.json" "$image"
date -u +%Y-%m-%dT%H:%M:%SZ > "$out/scan-completed-at.txt"
