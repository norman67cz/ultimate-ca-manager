#!/usr/bin/env bash
# Build once, export once. No registry login or publication in this script.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
command=${1:?usage: build-active24.sh build|verify OUTPUT SHA [VERSION]}
out=${2:?output directory required}
sha=${3:?source SHA required}
version=${4:-sha-${sha:0:12}}
[[ "$sha" =~ ^[0-9a-f]{40}$ && "$(git rev-parse HEAD)" = "$sha" ]] || { echo 'Source mismatch' >&2; exit 2; }
if [[ "$command" = verify ]]; then
  python3 scripts/ci/active24_ci.py verify --directory "$out" --sha "$sha" \
    --image-id "${EXPECTED_IMAGE_ID:-}" --archive-sha "${EXPECTED_ARCHIVE_SHA:-}"
  docker load --input "$out/image.tar"
  python3 - "$out" "$sha" <<'PY'
import json, subprocess, sys
from pathlib import Path
data = json.loads((Path(sys.argv[1]) / 'candidate.json').read_text())
image = json.loads(subprocess.check_output(['docker', 'image', 'inspect', data['image_id']]))[0]
labels = image['Config'].get('Labels', {})
if not (image['Id'] == data['image_id'] and image['Architecture'] == 'amd64'
        and image['Os'] == 'linux' and labels.get('org.opencontainers.image.revision') == sys.argv[2]
        and labels.get('org.opencontainers.image.version') == data['version']
        and labels.get('org.opencontainers.image.source') == 'https://github.com/norman67cz/ultimate-ca-manager'):
    raise SystemExit('Loaded image identity/platform/OCI labels do not match the candidate')
PY
  exit 0
fi
[[ "$command" = build ]] || exit 2
[[ "$version" =~ ^(active24-v[0-9]+\.[0-9]+\.[0-9]+|sha-[0-9a-f]{12})$ ]] || { echo 'Invalid version' >&2; exit 2; }
[[ -z "$(git status --porcelain)" || "${UCM_ALLOW_DIRTY_BUILD:-false}" = true ]] || { echo 'Dirty source tree' >&2; exit 2; }
mkdir -p "$out"
created=$(date -u +%Y-%m-%dT%H:%M:%SZ)
ref="ucm-active24-candidate:sha-${sha:0:12}"
args=(--platform linux/amd64 --load --tag "$ref" --metadata-file "$out/build-metadata.json"
  --build-arg "VCS_REF=$sha" --build-arg "VERSION=$version" --build-arg "BUILD_DATE=$created"
  --build-arg "UCM_APT_REFRESH=${UCM_BUILD_ID:-$created}"
  --build-arg OCI_SOURCE=https://github.com/norman67cz/ultimate-ca-manager)
# Optional BuildKit cache descriptors are executor configuration, not hardcoded paths.
[[ -z "${UCM_CACHE_FROM:-}" ]] || args+=(--cache-from "$UCM_CACHE_FROM")
[[ -z "${UCM_CACHE_TO:-}" ]] || args+=(--cache-to "$UCM_CACHE_TO")
docker buildx build "${args[@]}" .
docker image inspect "$ref" > "$out/image-inspect.json"
docker image save --output "$out/image.tar" "$ref"
python3 - "$out" "$sha" "$version" "$created" <<'PY'
import json, sys, subprocess
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import file_hash
out, sha, version, created = sys.argv[1:]
out = Path(out)
image = json.loads((out / 'image-inspect.json').read_text())[0]
data = dict(schema=1, sha=sha, version=version, created=created, image_id=image['Id'],
            archive_sha256=file_hash(out / 'image.tar'), platform='linux/amd64',
            source='https://github.com/norman67cz/ultimate-ca-manager',
            tree=subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], text=True).strip(),
            dirty=bool(subprocess.check_output(['git', 'status', '--porcelain'])),
            inputs={p: file_hash(p) for p in ['Dockerfile', 'VERSION', 'frontend/package-lock.json',
                                             'backend/requirements.txt', 'backend/requirements-dev.txt']})
(out / 'candidate.json').write_text(json.dumps(data, indent=2) + '\n')
PY
"$ROOT/scripts/ci/build-active24.sh" verify "$out" "$sha"
