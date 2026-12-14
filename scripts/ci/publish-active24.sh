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
: "${EXPECTED_IMAGE_ID:?trusted build output required}" "${EXPECTED_ARCHIVE_SHA:?trusted archive hash required}"
scripts/ci/build-active24.sh verify "$out" "$sha"
python3 - "$out" "$tag" <<'PY'
import json,sys
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import release_gate, execution_context
data=json.loads(Path(sys.argv[1], 'candidate.json').read_text())
if data['version'] != sys.argv[2] or data['dirty'] is not False:
    raise SystemExit('Only a clean candidate of the approved version can be published')
gate=json.loads(Path(sys.argv[1], 'release-gate.json').read_text())
context=execution_context(data['sha'])
if context['run_id'] == 'local' or gate.get('context') != context:
    raise SystemExit('Missing or mismatched run/attempt/policy evidence')
if gate.get('result') != 'success' or gate.get('sha') != data['sha'] or gate.get('image_id') != data['image_id']:
    raise SystemExit('Missing or mismatched release authorization evidence')
jobs=gate['jobs']
for job in ('regression', 'candidate', 'smoke'):
    if json.loads(jobs.get(job, {}).get('outputs', {}).get('context', 'null')) != context:
        raise SystemExit('Evidence from a different workflow run or attempt')
if jobs.get('policy', {}).get('outputs', {}).get('publish') != 'true':
    raise SystemExit('A rehearsal is not publication authorization')
release_gate(data['sha'], jobs, jobs['regression']['outputs']['validated_sha'],
             jobs['regression']['outputs']['level'], jobs['smoke']['outputs']['validated_sha'],
             jobs['smoke']['outputs']['image_id'], data['image_id'])
PY
image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$out/candidate.json")
repo=ghcr.io/norman67cz/ultimate-ca-manager-active24
# A single version tag is the commit point. There is no second mutable alias.
target="$repo:$tag"
if docker buildx imagetools inspect "$target" > "$out/registry-check.log" 2>&1; then
    echo "Refusing to overwrite existing image tag: $target" >&2; exit 1
fi
# A network/authentication failure is not proof that the tag is absent.
grep -Ei 'manifest unknown|name unknown' "$out/registry-check.log" >/dev/null || {
    cat "$out/registry-check.log" >&2; exit 1;
}
# Re-resolve lightweight AND annotated tags just before the only registry write.
refs=$(git ls-remote origin refs/heads/main "refs/tags/$tag" "refs/tags/$tag^{}")
python3 - "$refs" "$sha" "$tag" <<'PY'
import sys
rows = dict(line.split()[::-1] for line in sys.argv[1].splitlines())
tag = 'refs/tags/' + sys.argv[3]
if rows.get('refs/heads/main') != sys.argv[2] or rows.get(tag + '^{}', rows.get(tag)) != sys.argv[2]:
    raise SystemExit('Release tag/main changed before publication')
PY
docker tag "$image" "$target"
docker push "$target"
docker buildx imagetools inspect --raw "$repo:$tag" > "$out/published-manifest.json"
docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$repo:$tag" > "$out/published-digest.txt"
python3 - "$out" "$image" "$repo" <<'PY'
import re,json,sys,subprocess,hashlib
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import verify_registry_manifest
out=Path(sys.argv[1]); raw=(out/'published-manifest.json').read_bytes()
manifest=json.loads(raw)
def resolve(digest):
    return json.loads(subprocess.check_output(['docker', 'buildx', 'imagetools', 'inspect',
                                               '--raw', sys.argv[3] + '@' + digest]))
candidate=json.loads((out/'candidate.json').read_text())
verify_registry_manifest(manifest, candidate['oci']['config_digest'], resolve)
digest=(out/'published-digest.txt').read_text().strip()
raw_digest='sha256:' + hashlib.sha256(raw).hexdigest()
# imagetools may append one display newline to the registry response.
raw_digests={raw_digest}
if raw.endswith(b'\n'):
    raw_digests.add('sha256:' + hashlib.sha256(raw[:-1]).hexdigest())
if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) or digest not in raw_digests or digest != candidate['oci']['root_digest']:
    raise SystemExit('Registry root manifest differs from the verified archive; do not retry automatically')
(out/'publication.json').write_text(json.dumps(dict(image_id=sys.argv[2],
    manifest_digest=digest),indent=2)+'\n')
PY
