#!/usr/bin/env bash
# Shared test commands. Provision dependencies/services separately; never install
# system packages here. Run only in an isolated checkout without production .env.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
[[ ! -e .env ]] || { echo 'Refusing tests in a checkout with .env' >&2; exit 2; }
PYTHON=${PYTHON:-python3}
unset ACTIVE24_API_KEY ACTIVE24_API_SECRET ACTIVE24_TEST_ZONE
export UCM_ENV=test UCM_DEV_MODE=true HTTP_REDIRECT=false CSRF_DISABLED=true
export SECRET_KEY=active24-isolated-test-only INITIAL_ADMIN_PASSWORD=changeme123
mode=${1:?usage: validate-active24.sh MODE [SHARD]}
shard=${2:-1}
pg_app_shards=4
pytest_run() { (cd backend; "$PYTHON" -m pytest --tb=short "$@"); }
sharded() {
  local count=$1 list=$2 distribution=$3 files
  cd backend
  files=$(../scripts/ci/shard-tests.sh "$shard" "$count" ${list:+"$list"})
  [[ -n "$files" ]] || { echo 'Empty test shard' >&2; exit 2; }
  mapfile -t selected <<< "$files"
  if [[ "$distribution" = serial ]]; then
    "$PYTHON" -m pytest --tb=short --durations=30 "${selected[@]}"
  else
    "$PYTHON" -m pytest --tb=short -n "${UCM_TEST_WORKERS:-4}" --dist "$distribution" "${selected[@]}"
  fi
}
case "$mode" in
  lint) "$PYTHON" -m ruff check backend/ scripts/ci/active24_ci.py --select F --ignore F401,F541,F811,F841 ;;
  typecheck) echo 'N/A: this JavaScript/Python repository has no configured TypeScript/mypy check' ;;
  frontend) (cd frontend; npm test -- --run; npm run lint; npm run check:i18n) ;;
  frontend-build) (cd frontend; npm run build) ;;
  active24) PYTHON="$PYTHON" scripts/ci/test-active24.sh -n "${UCM_TEST_WORKERS:-4}" --dist loadfile ;;
  backend) export SHARD_EXCLUDE=../scripts/ci/fault-scenario-tests.txt; sharded 2 '' loadfile ;;
  faults) sharded 7 ../scripts/ci/fault-scenario-tests.txt load ;;
  sequential) pytest_run --durations=30 -m 'not ha and not slow and not active24_live' ;;
  pg)
    : "${UCM_TEST_POSTGRES_URL:?isolated PG service required}" "${UCM_TEST_PG_URL:?unprivileged PG role required}"
    case "$shard" in
      marked) pytest_run -m postgres tests/ ;;
      opt-in) pytest_run tests/test_backup_cross_installation.py tests/test_restore_reference_resolution_pg.py \
        tests/test_database_migration_matrix.py tests/test_database_migration_scale.py tests/test_database_admin.py \
        tests/test_migration_runner_pg.py tests/test_scep_intune_ca_lock_pg.py ;;
      *) echo 'Unknown PG partition' >&2; exit 2 ;;
    esac ;;
  pg-app) : "${UCM_TEST_APP_PG_URL:?isolated PG application database required}"; sharded "$pg_app_shards" ../scripts/ci/pg-app-tests.txt serial ;;
  ha)
    : "${UCM_TEST_PG_URL:?isolated unprivileged PG service required}"
    export UCM_TEST_HA=1
    cd backend
    files=$(../scripts/ci/ha-bench-shard.sh "$shard")
    [[ -n "$files" ]]
    mapfile -t selected <<< "$files"
    "$PYTHON" -m pytest --tb=short -m ha "${selected[@]}" ;;
  softhsm) : "${SOFTHSM2_CONF:?isolated token directory required}"; export UCM_TEST_REQUIRE_SOFTHSM=1; pytest_run -rs -m needs_softhsm tests/ ;;
  gssapi) export UCM_TEST_REQUIRE_GSSAPI=1; pytest_run -rs -m needs_gssapi tests/ ;;
  redis) export UCM_TEST_REQUIRE_REDIS=1; pytest_run -rs -m needs_redis tests/ ;;
  e2e) UCM_PYTHON="$PYTHON" bash scripts/ci/e2e.sh ;;
  helm)
    helm lint charts/ucm
    helm template t charts/ucm >/dev/null
    ha=(--set ha.enabled=true --set replicaCount=2 --set database.type=postgresql \
      --set database.databaseUrl=postgresql://u:p@db/ucm --set secrets.keyEncryptionKey=K \
      --set secrets.dbEncryptionKey=D --set secrets.secretKey=S)
    helm lint charts/ucm "${ha[@]}"
    helm template t charts/ucm "${ha[@]}" >/dev/null
    pytest_run -rs tests/test_helm_ha.py tests/test_helm_db_key.py tests/test_helm_security_context.py \
      tests/test_helm_initial_admin_password.py tests/test_no_jwt_secret_generated.py tests/test_health_ha.py \
      tests/test_compose_ha.py tests/test_entrypoint_ha_database.py ;;
  standard|full)
    # Infrastructure must already provide the documented ephemeral services.
    for task in lint typecheck frontend active24; do "$ROOT/scripts/ci/validate-active24.sh" "$task"; done
    for part in 1 2; do "$ROOT/scripts/ci/validate-active24.sh" backend "$part"; done
    for part in marked opt-in; do "$ROOT/scripts/ci/validate-active24.sh" pg "$part"; done
    for task in softhsm gssapi redis helm e2e; do "$ROOT/scripts/ci/validate-active24.sh" "$task"; done
    if [[ "$mode" = full ]]; then
      for part in 1 2 3 4 5 6 7; do "$ROOT/scripts/ci/validate-active24.sh" faults "$part"; done
      "$ROOT/scripts/ci/validate-active24.sh" sequential
      for ((part=1; part<=pg_app_shards; part++)); do "$ROOT/scripts/ci/validate-active24.sh" pg-app "$part"; done
      for part in crash-crl jobs restore rest; do "$ROOT/scripts/ci/validate-active24.sh" ha "$part"; done
    fi
    echo 'Test profile complete; Docker/FIPS build, image scan and smoke are separate required build stages.' ;;
  *) echo "Unknown validation mode: $mode" >&2; exit 2 ;;
esac
