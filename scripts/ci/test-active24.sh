#!/usr/bin/env bash
# Run from any directory; PYTHON may name an isolated virtualenv interpreter.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../backend"
export UCM_DEV_MODE=true
exec "${PYTHON:-python3}" -m pytest -q -m 'not ha and not active24_live and not postgres' \
  tests/test_dns_provider_active24.py \
  tests/test_active24_upgrade.py \
  tests/test_acme_local_domain_suffix.py \
  tests/test_cabf_acme.py \
  tests/test_eab_allowed_domains.py \
  tests/test_acme_local_domain_signing_ca.py \
  tests/test_acme_renewal_dns_cleanup.py \
  tests/test_acme_proxy_ca_account.py \
  tests/test_acme_proxy_resolution.py \
  tests/test_acme_proxy_dns_refusal.py \
  tests/test_acme_dns_txt_lock_paths.py \
  tests/test_dns_delete_by_value.py \
  tests/test_acme_dns_single_value.py \
  tests/test_acme_proxy_identifier_syntax.py \
  tests/test_acme_client_identifier_rule.py \
  tests/test_upgrade_from_2_254.py \
  tests/test_major_upgrade_guard.py \
  tests/test_entrypoint_major_upgrade.py "$@"
