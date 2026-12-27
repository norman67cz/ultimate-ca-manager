# ACTIVE24 3.10.0 → UCM 3.12 upgrade plan

This is a **plan for qualification**, not an instruction to deploy the local G08 candidate. ACTIVE24 has no separate production 3.11 release. The intended direct starting point is the published ACTIVE24 3.10.0 image and its matching persistent data. Use the exact source SHA and OCI digest approved in the later release gate; do not infer them from a mutable tag. Review [upstream 3.12 notes](../UPGRADE.md#upgrading-to-v312) and the [3.10 upgrade limits](ACTIVE24_UPGRADE_3.10.md).

## Stop conditions before changing a server

- Stop if the actual deployed source, image digest, database schema, mounted volumes or encryption keys differ from the documented starting set. Resolve drift before testing a direct route.
- Stop if a consistent backup cannot be restored in an isolated instance, free disk space is insufficient for migrations, or another application node or scheduler can write during the snapshot.
- Stop if a second administrator sign-in method has not been tested independently of the YubiKey, or if effective permissions and PKI/audit inventories cannot be compared after upgrade.
- Stop if the exact candidate has not passed the later SQLite and PostgreSQL 16 migration, rollback, L3, OCI parity, security, smoke and release gates. A test failure may establish a need for a 3.11 intermediate step; the existence of 3.11 alone does not.

## Consistent recovery set

Record the current image digest, database version, volume mounts, numeric ownership (UCM UID 1000/GID 998), configuration and enabled features. Inventory certificate and CA IDs, fingerprints, key references, chains, revocations, CRL/OCSP/SSH KRL, pending and offline CAs, Local ACME namespaces, ACTIVE24 credentials **by identifier only**, EAB bindings, audit chain and `foreign_resource` coverage. Record effective permissions for administrators, restricted roles, groups, inherited grants and API keys. Preserve evidence privately; never put secrets in release artifacts.

Coordinate an outage of **all** UCM writers and schedulers. Take one consistent recovery set containing the database, `/opt/ucm/data`, `/etc/ucm`, effective Compose configuration, mounted secrets, `master.key`, `audit-chain.keys`, TLS and other configured key locations, and any separate SoftHSM token/configuration volumes. Preserve ownership, modes and checksums. For SQLite, copy the stopped database plus applicable WAL files or use SQLite's consistent snapshot API. Reserve space for its migration transactions, WAL, temporary files and a second copy of large tables; measure the peak on a representative restored copy. For PostgreSQL 16, use a consistent dump or physical snapshot with roles, extensions, ownership and sequences. Keep the 3.10.0 image available by digest. Restore the entire set to an isolated instance and verify it **before** the production change. An application backup archive is an additional portability test, not a substitute for this exact rollback set.

## First start and data checks

Start one 3.12 node against the copied or approved pre-upgrade data while other writers remain stopped. Capture migration journal, health and error logs. Database migrations must run once, in order, and a second and third start must not rerun them:

| Migration | Expected change and post-check |
| --- | --- |
| 203 | Adds the ACME renewal-without-approval option, initially off on every policy. Existing approvals still apply. |
| 204 | Adds ACME device-attestation tables and columns. Device issuance remains off until explicitly enabled. |
| 205 | Adds the CA tag field. Existing CAs have no tag; verify list/filter behavior after tagging a synthetic CA. |
| 206 | Normalizes custom roles previously inheriting a built-in role to preserve their old effective rights. Compare each role, group and API key against the pre-upgrade inventory; reattaching a built-in parent later is a new permission decision. |
| 207 | Adds key-recovery approval expiry. Older uncollected approvals can expire immediately based on their original approval time; require a new request rather than extending one silently. |

Backup `SCHEMA_VERSION` and `MIN_READER_SCHEMA_VERSION` both remain **3**. Test restoration of 3.10 and 3.12 application archives into separate clean 3.12 instances, then make and restore a new 3.12 archive. Check object identity, CA/key links and effective permissions after every restore. The earlier G06 limitation for functional archives created before 3.10 and the documented incomplete verifiability of historical audit-object links still apply. A filtered object history alone does not prove cryptographic integrity; inspect global audit and verification coverage. G06-F01 remains an unperformed negative database scenario.

Compare PKI fingerprints, private-key/HSM references without exporting keys, CA status, revocations, CRL/OCSP/KRL, audit seals and object links. Check ACTIVE24 DNS-01 with a synthetic transport, Local ACME isolation and EAB, ACME proxy and renewal policy, and whether new device-attestation and renewal-without-approval options remain disabled. Confirm JSON request automation sends an object with `Content-Type: application/json` where a body is used. Verify administrator password/TOTP or other fallback, WebAuthn, 2FA backup codes and unlock. Physical YubiKey testing in Safari and Firefox is deferred to operational acceptance; automated WebAuthn tests remain mandatory before release.

## HA and rollback

Prefer coordinated stop of all nodes and restart only after every node uses 3.12. An older node can ignore CA tag filters and the key-recovery deadline. A 3.11 node can misclassify device accounts lacking EAB; do not enable device attestation while it remains. Backup or restore from an older node after new built-in-role inheritance is used can change rights. Test mixed-version operation separately if the production topology cannot avoid it. Do not rely on the newer feature until all nodes are upgraded.

For rollback, stop every 3.12 writer. Preserve the failed candidate's data separately for diagnosis. Restore the original **consistent pre-migration** database, data/configuration volumes and keys together, with permissions intact. Start the recorded original 3.10.0 image against only that restored set. Compare health, IDs, fingerprints, keys, audit and effective access to the pre-upgrade inventory before reopening service. **Never start 3.10.0 against a database already migrated or written by 3.12.**

## Qualification matrix for G08.03 and later

| Check | Input and expected result | Evidence | Stop criterion |
| --- | --- | --- | --- |
| Full L3 | One exact final source commit; all mandatory SQLite, PostgreSQL, frontend, browser, auth, ACME, HSM, HA and fault suites pass | Complete run/attempt, itemized results, justified SKIP | Any required failure, skipped job or mixed source SHA |
| OCI and parity | Build once from that commit; all declared Python inventories match the installed candidate runtime | OCI index, platform/config digests, inventory hashes | Missing inventory or mismatch |
| Direct migration | Isolated synthetic 3.10.0 SQLite and PG16 recovery sets migrate through 203–207; two restarts; PKI, RBAC and audit compare | DB counts/IDs, fingerprints, logs, timings, checksums | Data loss, key change, audit break or unintended access gain |
| Backup/restore and rollback | Both old/new archives restore into clean 3.12 as documented; exact original set boots on 3.10.0 | Archive and recovery-set hashes, restored inventories | Failed restore, bad ownership or rollback mismatch |
| Security and release | SBOM and complete Trivy report; candidate and baseline scanned with same current database; smoke tests and G05 approval gate pass | Scanner DB age, evidence SHA, candidate OCI digest, owner decisions | Missing/expired evidence or unapproved required risk |

D07.02 baseline change is not approved by this plan. No individual risk acceptance from a previous release carries over. Review Helm and other previously unperformed scenarios explicitly in the qualification protocol.
