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
sys.path.insert(0, 'scripts/ci')
from active24_oci import verify_loaded_image
data = json.loads((Path(sys.argv[1]) / 'candidate.json').read_text())
image = json.loads(subprocess.check_output(['docker', 'image', 'inspect', data['image_id']]))[0]
verify_loaded_image(image, data['oci'], sys.argv[2], data['version'],
                    'https://github.com/norman67cz/ultimate-ca-manager')
PY
  exit 0
fi
[[ "$command" = build ]] || exit 2
[[ "$version" =~ ^(active24-v[0-9]+\.[0-9]+\.[0-9]+|sha-[0-9a-f]{12})$ ]] || { echo 'Invalid version' >&2; exit 2; }
[[ -z "$(git status --porcelain)" ]] || { echo 'Dirty source tree' >&2; exit 2; }
docker info --format '{{json .DriverStatus}}' | grep -Fq 'io.containerd.snapshotter.v1' || {
  echo 'OCI release archives require Docker with the containerd image store; legacy export is unsupported' >&2
  exit 2
}
mkdir -p "$out"
created=$(date -u +%Y-%m-%dT%H:%M:%SZ)
ref="ucm-active24-candidate:sha-${sha:0:12}"
args=(--pull --no-cache --platform linux/amd64 --load --tag "$ref" --metadata-file "$out/build-metadata.json"
  --build-arg "VCS_REF=$sha" --build-arg "VERSION=$version" --build-arg "BUILD_DATE=$created"
  --build-arg "UCM_APT_REFRESH=${UCM_BUILD_ID:-$created}"
  --build-arg OCI_SOURCE=https://github.com/norman67cz/ultimate-ca-manager)
# Release builds never import a PR/default-branch cache. Use an ephemeral builder.
[[ -z "${UCM_CACHE_FROM:-}${UCM_CACHE_TO:-}" ]] || { echo 'Release cache import/export is prohibited' >&2; exit 2; }
BUILDX_METADATA_PROVENANCE=max docker buildx build "${args[@]}" .
docker image inspect "$ref" > "$out/image-inspect.json"
docker image save --output "$out/image.tar" "$ref"
# Record the resolved runtime, without maintaining a fork-owned dependency lock.
docker run --rm --pull=never --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --entrypoint /opt/ucm/venv/bin/python "$ref" \
  -c 'import importlib.metadata as m,json; print(json.dumps(sorted([{"name":d.metadata["Name"],"version":d.version} for d in m.distributions()],key=lambda d:d["name"].lower()),indent=2))' \
  > "$out/runtime-python.json"
python3 - "$out" "$sha" "$version" "$created" <<'PY'
import json, sys, subprocess
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import file_hash, execution_context
from active24_oci import archive_identity, verify_loaded_image
out, sha, version, created = sys.argv[1:]
out = Path(out)
image = json.loads((out / 'image-inspect.json').read_text())[0]
oci = archive_identity(out / 'image.tar')
verify_loaded_image(image, oci, sha, version, 'https://github.com/norman67cz/ultimate-ca-manager')
data = dict(schema=2, sha=sha, version=version, created=created, image_id=image['Id'],
            oci=oci, context=execution_context(sha),
            archive_sha256=file_hash(out / 'image.tar'), platform='linux/amd64',
            source='https://github.com/norman67cz/ultimate-ca-manager',
            tree=subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], text=True).strip(),
            dirty=bool(subprocess.check_output(['git', 'status', '--porcelain'])),
            runtime_python_sha256=file_hash(out / 'runtime-python.json'),
            build_metadata_sha256=file_hash(out / 'build-metadata.json'),
            inputs={p: file_hash(p) for p in ['Dockerfile', 'VERSION', 'frontend/package-lock.json',
                                             'backend/requirements.txt', 'backend/requirements-dev.txt']})
(out / 'candidate.json').write_text(json.dumps(data, indent=2) + '\n')
PY
"$ROOT/scripts/ci/build-active24.sh" verify "$out" "$sha"
