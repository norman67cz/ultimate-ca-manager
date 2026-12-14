#!/usr/bin/env bash
# Separate, explicitly authorized publisher. Never builds an image.
# Executor provides authenticated Docker and trusted release gate outputs.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:?candidate directory required}
sha=${2:?source SHA required}
tag=${3:?release tag required}
[[ "${UCM_PUBLISH_APPROVED:-false}" = true ]] || { echo 'Publication not approved' >&2; exit 2; }
[[ "$tag" =~ ^active24-v[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
scripts/ci/build-active24.sh verify "$out" "$sha"
python3 - "$out" "$tag" <<'PY'
import json,sys
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import release_gate
data=json.loads(Path(sys.argv[1], 'candidate.json').read_text())
if data['version'] != sys.argv[2] or data['dirty'] is not False:
    raise SystemExit('Only a clean candidate of the approved version can be published')
gate=json.loads(Path(sys.argv[1], 'release-gate.json').read_text())
if gate.get('result') != 'success' or gate.get('sha') != data['sha'] or gate.get('image_id') != data['image_id']:
    raise SystemExit('Missing or mismatched release authorization evidence')
jobs=gate['jobs']
if jobs.get('policy', {}).get('outputs', {}).get('publish') != 'true':
    raise SystemExit('A rehearsal is not publication authorization')
release_gate(data['sha'], jobs, jobs['regression']['outputs']['validated_sha'],
             jobs['regression']['outputs']['level'], jobs['smoke']['outputs']['validated_sha'],
             jobs['smoke']['outputs']['image_id'], data['image_id'])
PY
image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$out/candidate.json")
repo=ghcr.io/norman67cz/ultimate-ca-manager-active24
for target in "$repo:$tag" "$repo:sha-${sha:0:12}"; do
  if docker buildx imagetools inspect "$target" > "$out/registry-check.log" 2>&1; then
    echo "Refusing to overwrite existing image tag: $target" >&2; exit 1
  fi
  # A network/authentication failure is not proof that the tag is absent.
  grep -Ei 'manifest unknown|name unknown|: not found' "$out/registry-check.log" >/dev/null || {
    cat "$out/registry-check.log" >&2; exit 1;
  }
done
for target in "$repo:$tag" "$repo:sha-${sha:0:12}"; do
  docker tag "$image" "$target"
  docker push "$target"
done
docker buildx imagetools inspect --raw "$repo:$tag" > "$out/published-manifest.json"
docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$repo:$tag" > "$out/published-digest.txt"
python3 - "$out" "$image" "$repo" <<'PY'
import re,json,sys,subprocess
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import verify_registry_manifest
out=Path(sys.argv[1]); raw=(out/'published-manifest.json').read_bytes()
manifest=json.loads(raw)
def resolve(digest):
    return json.loads(subprocess.check_output(['docker', 'buildx', 'imagetools', 'inspect',
                                               '--raw', sys.argv[3] + '@' + digest]))
verify_registry_manifest(manifest, sys.argv[2], resolve)
digest=(out/'published-digest.txt').read_text().strip()
if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
    raise SystemExit('Invalid registry manifest digest')
(out/'publication.json').write_text(json.dumps(dict(image_id=sys.argv[2],
    manifest_digest=digest),indent=2)+'\n')
PY
