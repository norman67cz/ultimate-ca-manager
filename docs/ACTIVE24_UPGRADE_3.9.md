# ACTIVE24 upgrade from 3.8.3 to upstream 3.9

Candidate base: upstream `v3.9`, `2b613b74c01cacf93d8b944d0e2ae1d0a277d653`.
Approved fork image tag: `active24-v3.9.1`. This document does not authorize or
claim publication. Production publication remains disabled until acceptance.

## Compatibility

Read [upstream upgrade notes](../UPGRADE.md#upgrading-to-v39).
This is a 3.x upgrade; an installation already on 3.8.3 does not repeat the 2.254 bridge.
ACTIVE24 credentials, Local ACME namespace policy, EAB restrictions and existing
WebAuthn credentials retain their formats. No fork-owned schema change is added.
Upstream requirements and runtime base are unchanged between the selected 3.8/3.9
revisions; a fresh image can still resolve newer transitive or OS packages.

Upstream migration 195 widens duration columns to BIGINT on PostgreSQL and adds
`certificate_templates.no_expiry=false` for existing rows; SQLite retains its
64-bit integers. Migration 196 adds SSH revocation tombstones and backup support.
Both are idempotent and run automatically on SQLite/PostgreSQL. They do not
reissue existing certificates or introduce a fork-owned key migration.

SSH requests above a CA's nonzero maximum TTL now fail instead of being silently
capped. In HA, do not issue without expiry or delete such SSH certificates until
all nodes are upgraded. Upstream also closes mTLS sessions under revoked/held CAs.
The temporary WebAuthn timeout patch remains necessary in upstream 3.9.

## Deployment after acceptance

1. Record the approved source SHA, image OCI digest, complete test results and scan
   database/version. Use the same verified candidate; do not rebuild for publication.
2. Take a consistent backup of the database and persistent data plus configuration,
   including `/opt/ucm/data` and `/etc/ucm` (especially `master.key`). Preserve the
   exact compose configuration, encryption secrets and current 3.8.3 image digest.
   For PostgreSQL use a consistent logical backup and preserve matching configuration.
3. Test the restore on isolated volumes before changing production. Do not copy
   production keys into this repository or into CI artifacts.
4. After publication is explicitly approved, pin compose to the approved new digest,
   pull the image and recreate only the UCM service. Check migration logs and health.
5. Verify existing login/YubiKey, provider configuration, Local ACME namespaces,
   CA/certificate fingerprints and renewal behavior. Hardware-key acceptance and
   a restored copy of the user's real database are separate from synthetic CI tests.

## Rollback

Stop the upgraded service before rollback. The robust rollback is the original
3.8.3 image plus the matching pre-upgrade database/data/configuration backup, restored
together into isolated/replaced volumes. Preserve the failed candidate's data for
diagnosis. Do not restore only the database while retaining mismatched encryption keys.

The migrations are additive/widening, but simply starting 3.8.3 against data written
using 3.9 no-expiry/tombstone semantics is not an accepted rollback procedure. No
schema downgrade or removal of tombstones is performed by this fork. Production
backup restoration and actual deployment remain outside this integration task.
