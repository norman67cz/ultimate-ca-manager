# ACTIVE24 fork implementation (UCM 3.8)

The `upgrade/active24-v3.8` branch merges upstream `v3.8`, commit
`42fc09d2180ea469f58fe53efa81df308bc98524`, into fork `main` at
`4d72550325d26ea7d22246ca2334f6db1b2acf35`. The existing fork history is retained.

## Preserved behavior

- Native ACTIVE24 registration, API Key and masked API Secret, encrypted storage,
  longest managed zone selection, relative TXT names and duplicate-write avoidance.
- Exact TXT cleanup: unrelated names and challenge values are never removed.
- Local ACME private suffixes such as `homeland`, including nested names and
  `*.homeland`; bare `homeland` is still refused as a certificate identifier.
- EAB allowed-domain suffix policy, without changing external client/proxy syntax.
- Frontend built from the same source revision inside Docker, local build output
  and assistant metadata excluded, OCI revision/version/source labels and GHCR tags.

## Adaptation to 3.8

Upstream now requires `delete_txt_record(domain, record_name, record_value)` on
all DNS providers. ACTIVE24 implements this contract directly and refuses an
empty or missing value before making any API call. The obsolete fork-only
`delete_txt_record_exact` hook is removed. UCM 3.8's client, proxy and renewal
implementations are kept, including per-record locks, sibling-order protection,
provider refusal handling and cleanup error logging. The client also retains
the fork behavior of returning a failed cleanup result to its caller. No ACTIVE24 schema migration
or credential format change is needed.

The provider remains an independent Python implementation; no acme.sh code or
runtime dependency is included. HMAC-SHA1 request signing follows the existing
ACTIVE24 contract.

## Validation and release

Run `PYTHON=/path/to/venv/bin/python scripts/ci/test-active24.sh` for the targeted
suite. Live DNS writes are excluded, even if credentials are present. The suite
checks the real provider registry and ACME client/proxy cleanup, alongside the
upstream renewal, locking, identifier and upgrade tests. The fork migration test
upgrades a populated synthetic 2.254 database and verifies encrypted credentials,
Local ACME CA mapping and EAB suffix restrictions survive repeated startup.

PR validation in the generated `active24-tests.yml` selects documentation,
standard or complete regression profiles. Its application test jobs come directly
from upstream `tests.yml`; only the ACTIVE24 adapter is maintained separately.
`build-active24-image.yml` runs complete regression for the exact release SHA,
builds one candidate, and requires image security and SQLite/PostgreSQL smoke checks.
Only a new `active24-v*` stable tag at the tip of `main` can publish the tested artifact;
manual branch runs are rehearsals. Publication remains disabled until G09 approval
and configuration of `ACTIVE24_PUBLICATION_ENABLED` and the protected environment.
See [ACTIVE24 CI/CD](ACTIVE24_CI.md) for gates, evidence and portable commands.
See [the upgrade guide](ACTIVE24_UPGRADE_3.8.md) for the mandatory 2.254 bridge,
backup and rollback requirements.
