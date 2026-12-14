#!/usr/bin/env bash
# Smoke the exact candidate by image ID, using fresh SQLite and PostgreSQL data.
# No production mounts, credentials or ACTIVE24 DNS API calls.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
out=${1:?candidate directory required}
sha=${2:?source SHA required}
scripts/ci/build-active24.sh verify "$out" "$sha"
image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$out/candidate.json")
prefix="ucm-smoke-$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
app="$prefix-app"; pg="$prefix-pg"; network="$prefix-net"
cleanup() {
  docker logs "$app" > "$out/container.log" 2>&1 || true
  docker rm -fv "$app" "$pg" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
export UCM_SMOKE_ADMIN_PASSWORD
UCM_SMOKE_ADMIN_PASSWORD="Smoke-$(python3 -c 'import secrets; print(secrets.token_hex(16))')-9z"
secret=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
pg_password=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
docker network create "$network" >/dev/null
run_app() {
  docker run -d --pull=never --name "$app" --network "$network" -p 127.0.0.1::8443 \
    -e "SECRET_KEY=$secret" -e "INITIAL_ADMIN_PASSWORD=$UCM_SMOKE_ADMIN_PASSWORD" "$@" "$image" >/dev/null
  port=$(docker port "$app" 8443/tcp | sed 's/.*://')
  scripts/ci/wait-health.sh "https://127.0.0.1:$port/api/v2/health" 120
  python3 scripts/smoke_release.py --version "$(cat VERSION)" --target "$mode=https://127.0.0.1:$port"
  # Exercise the provider shipped in this exact image. Replace its transport:
  # no DNS writes, network credentials or production provider configuration.
  docker exec -i -w /opt/ucm/backend "$app" /opt/ucm/venv/bin/python - <<'PY'
import base64
import hashlib
import hmac
from services.acme.dns_providers import get_provider_class
from services.acme.dns_providers.active24 import Active24DnsProvider
assert get_provider_class('active24') is Active24DnsProvider
provider = Active24DnsProvider({'api_key': 'smoke-id', 'api_secret': 'smoke-only'})
signature = hmac.new(b'smoke-only', b'POST /v2/check 1784720000', hashlib.sha1).hexdigest()
authorization = provider._headers('POST', '/v2/check?ignored=1', 1784720000)['Authorization']
assert base64.b64decode(authorization.split()[1]).decode() == 'smoke-id:' + signature
records = [{'id': 1, 'type': 'TXT', 'name': '_acme-challenge', 'content': 'unrelated'}]
deleted = []
def request(method, path, payload=None, params=None):
    if path == '/v1/user/self/service':
        return True, {'items': [{'serviceName': 'domain', 'name': 'example.test', 'id': 7}]}, ''
    if method == 'GET':
        return True, records, ''  # deliberately return unrelated records too
    if method == 'POST':
        assert payload['name'] == '_acme-challenge' and payload['ttl'] >= 300
        records.append(dict(payload, id=2))
        return True, {}, ''
    if method == 'DELETE':
        deleted.append(path)
        return True, None, ''
    raise AssertionError('unexpected transport call')
provider._request = request
assert provider.create_txt_record('example.test', '_acme-challenge.example.test', 'challenge')[0]
assert provider.delete_txt_record('example.test', '_acme-challenge.example.test', 'challenge')[0]
assert deleted == ['/v2/service/7/dns/record/2']
assert not provider.delete_txt_record('example.test', '_acme-challenge.example.test', '')[0]
print('packaged ACTIVE24 registry, HMAC, TXT create and exact cleanup: PASS (mock transport)')
PY
  docker logs "$app" > "$out/smoke-$mode.log" 2>&1
  docker stop --time 30 "$app" >/dev/null
  code=$(docker inspect --format '{{.State.ExitCode}}' "$app")
  [[ "$code" = 0 ]] || { echo 'Container needed SIGKILL' >&2; exit 1; }
  docker rm -v "$app" >/dev/null
}
mode=sqlite
run_app
docker run -d --name "$pg" --network "$network" --network-alias postgres \
  -e POSTGRES_USER=ucm -e "POSTGRES_PASSWORD=$pg_password" -e POSTGRES_DB=ucm \
  "${UCM_SMOKE_POSTGRES_IMAGE:-postgres:16}" >/dev/null
ready=false
for _ in $(seq 1 60); do
  if docker exec "$pg" pg_isready -U ucm >/dev/null 2>&1; then ready=true; break; fi
  sleep 1
done
[[ "$ready" = true ]]
mode=postgres
run_app -e "DATABASE_URL=postgresql://ucm:$pg_password@postgres:5432/ucm"
python3 - "$out" "$sha" "$image" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, 'scripts/ci')
from active24_ci import execution_context
Path(sys.argv[1], 'smoke.json').write_text(json.dumps(dict(schema=2, sha=sys.argv[2], context=execution_context(sys.argv[2]),
    image_id=sys.argv[3], sqlite='success', postgres='success', active24_provider='success (mock transport)', result='success'), indent=2)+'\n')
PY
