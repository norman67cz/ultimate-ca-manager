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
: "${EXPECTED_IMAGE_ID:?trusted build output required}" "${EXPECTED_ARCHIVE_SHA:?trusted archive hash required}" "${EXPECTED_RISK_SHA:?trusted protected gate review required}"
scripts/ci/build-active24.sh verify "$out" "$sha"
python3 - "$out" "$tag" <<'PY'
import json,sys,os
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import release_gate, execution_context
from active24_risk import check as verify_risk
from active24_python import verify as verify_python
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
verify_python(sys.argv[1], jobs.get('regression', {}).get('outputs', {}).get('validation_sha', ''))
verify_risk(sys.argv[1], jobs.get('candidate', {}).get('outputs', {}).get('scan_sha', ''),
            receipt_hash=os.environ['EXPECTED_RISK_SHA'])
if jobs.get('policy', {}).get('outputs', {}).get('publish') != 'true':
    raise SystemExit('A rehearsal is not publication authorization')
release_gate(data['sha'], jobs, jobs['regression']['outputs']['validated_sha'],
             jobs['regression']['outputs']['level'], jobs['smoke']['outputs']['validated_sha'],
             jobs['smoke']['outputs']['image_id'], data['image_id'])
PY
image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$out/candidate.json")
repo=ghcr.io/norman67cz/ultimate-ca-manager-active24
# Separate non-production package; must be provisioned with approved ACLs first.
staging="ghcr.io/norman67cz/ultimate-ca-manager-active24-candidates:run-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
target="$repo:$tag"
absent() {
  python3 scripts/ci/active24_registry.py "$1" > "$out/registry-check.log" 2>&1 || {
    cat "$out/registry-check.log" >&2; exit 1;
  }
}
record() {
  python3 - "$out" "$1" "$staging" "$target" <<'PYSTATE'
import json,sys
from pathlib import Path
out=Path(sys.argv[1]); candidate=json.loads((out/'candidate.json').read_text())
(out/'publication-state.json').write_text(json.dumps(dict(phase=sys.argv[2], staging=sys.argv[3],
    target=sys.argv[4], root_digest=candidate['oci']['root_digest'], context=candidate['context']),indent=2)+'\n')
PYSTATE
}
verify_registry() {
  python3 - "$out" "$1" "$2" <<'PYVERIFY'
import json,sys
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import registry_identity
out=Path(sys.argv[1]); candidate=json.loads((out/'candidate.json').read_text())
identity=registry_identity(sys.argv[2], candidate)
(out/sys.argv[3]).write_text(json.dumps(identity,indent=2)+'\n')
PYVERIFY
}
absent "$target"
absent "$staging"
record staging_started
docker tag "$image" "$staging"
docker push "$staging"
verify_registry "$staging" staging-verification.json
record staging_verified
# Recheck destination and Git refs after staging, immediately before production write.
absent "$target"
refs=$(git ls-remote origin refs/heads/main "refs/tags/$tag" "refs/tags/$tag^{}")
python3 - "$refs" "$sha" "$tag" <<'PYREF'
import sys
rows = dict(line.split()[::-1] for line in sys.argv[1].splitlines())
tag = 'refs/tags/' + sys.argv[3]
if rows.get('refs/heads/main') != sys.argv[2] or rows.get(tag + '^{}', rows.get(tag)) != sys.argv[2]:
    raise SystemExit('Release tag/main changed before publication')
PYREF
# Re-evaluate freshness/expiry after staging as well; waiting never extends approval.
scan_sha=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["jobs"]["candidate"]["outputs"]["scan_sha"])' "$out/release-gate.json")
python3 scripts/ci/active24_risk.py "$out" --scan-hash "$scan_sha" --receipt-hash "$EXPECTED_RISK_SHA"
record production_started
# Same local verified OCI graph, never a new build or a pull of a mutable tag.
docker tag "$image" "$target"
docker push "$target"
verify_registry "$target" publication.json
record completed
