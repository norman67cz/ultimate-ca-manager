# ACTIVE24 upgrade from 3.9.1 to UCM 3.10

This guide covers a direct upgrade from ACTIVE24 3.9.1 on SQLite or PostgreSQL.
Use the explicitly approved target image digest and record the current image
digest before maintenance. [Upstream 3.10 upgrade notes](../UPGRADE.md#upgrading-to-v310)

## Before the maintenance window

Before starting the production upgrade, verify that an alternative administrator
sign-in method works and has the necessary privileges. Test it independently
of the YubiKey you normally use.

1. Record the database type and version, data and configuration mounts, current
   image digest, and a pre-upgrade inventory. Include CA and certificate IDs and
   fingerprints, revocations, pending and offline CAs, HSM key references,
   ACME providers and accounts, Local ACME namespaces, and audit integrity.
   Export an inventory of effective CA permissions for roles, groups, inherited
   roles, and API keys. Review accounts that need access to only selected CAs.
2. Stop all UCM writers, including additional nodes and schedulers, before
   taking the database and volume backups. Make one consistent recovery set.
   Include `/opt/ucm/data`, `/etc/ucm`, the effective Compose configuration,
   mounted secrets and encryption configuration, and any separate database,
   TLS, audit or SoftHSM storage. Retain the original `master.key` and
   `audit-chain.keys`, custom key locations and any explicitly configured
   database encryption key. Capture permissions and numeric owners, including
   UID 1000 and GID 998. Store the recovery set securely.
3. For SQLite, archive the stopped instance's entire database storage, including
   a separate database path and any matching WAL files, or use SQLite's
   consistent snapshot mechanism and preserve the matching configuration and
   data files. For PostgreSQL, use a consistent database-level backup such as
   `pg_dump -Fc`, including schema, rows and sequences. Preserve the PostgreSQL
   roles, privileges and extensions needed for restore. The database server
   may remain online for the dump while UCM writers are stopped. Verify the
   recovery set by restoring it in isolation before touching the live system.
   [SQLite backup](https://sqlite.org/backup.html) · [PostgreSQL backup](https://www.postgresql.org/docs/16/app-pgdump.html) · [PostgreSQL restore](https://www.postgresql.org/docs/16/app-pgrestore.html)
4. Measure free space on the actual SQLite volume. Allow roughly twice the size
   of the certificates table for step 197 and twice the combined size of the
   three SSH tables for step 199. A conservative budget is twice the sum of
   all four tables, plus room for the audit index, WAL/checkpoint, temporary
   work and any backups stored on the same filesystem. For PostgreSQL reserve
   capacity for the audit index, database growth, WAL and backups. Plan the
   maintenance time from a representative restored copy. Small synthetic
   fixtures cannot establish the duration or peak footprint of a large database.
5. Keep the 3.9.1 image available by digest. Record hashes for the backups and
   keep them outside the writable application volumes. A UCM application
   archive is a useful additional recovery source. The raw database and
   matching volumes are required for an exact rollback.

## First start and migrations

Start one 3.10 application instance against the pre-upgrade database and
existing mounts. Keep other writers stopped until the migration journal and
validation checks are complete. Record the migration log. Check that the health
response reports a usable instance and that startup did not enter safe mode.
When the first node passes, start any additional nodes at the same target
version.

| Step | Expected change |
| --- | --- |
| 197 | SQLite rebuilds the certificates table. SQLite and PostgreSQL keep future certificate IDs above IDs still named by historical references. |
| 198 | Creates an audit index on resource type and resource ID. Duration and lock impact depend on the audit table size. |
| 199 | SQLite rebuilds the SSH CA, certificate and host tables. Both backends keep their allocated IDs above historical references. |
| 200 | Adds `foreign_resource` to audit entries. Entries present during a direct upgrade retain original IDs, seals and links. Review any audit CSV consumers for the new trailing column. |
| 201 | Normalizes a scoped `read:cas` beside direct `write:cas` on roles and groups to global `read:cas`. Runtime authorization applies the implication to inherited grants and applicable API keys. |
| 202 | Reclassifies existing proxy orders by their CA account's exact directory URL. The known Let's Encrypt URLs use `production` or `staging`, and other directories use `custom`. Direct orders are outside this migration. |

A role or group with its own `write:cas` can retain explicit global `read:cas`
after write access is removed. Reapply the intended read scope explicitly.
Review inherited and group grants as well as key scopes. A scoped-read account
must have no `write:cas` grant through any of those paths.

## After the upgrade

- Compare existing CA and certificate IDs, fingerprints, issuer/key links,
  revocations, CRL numbering and publication, OCSP, and SSH KRL with the
  inventory. Confirm that HSM references still resolve and that offline CAs
  remain offline. Test a representative pending CA and check for duplicates.
- Confirm ACTIVE24 DNS-01 settings, Local ACME namespace isolation and EAB
  bindings or restrictions. Verify representative renewal and proxy behavior.
  Check the environment of old proxy orders using a custom CA directory.
- Check scoped access with test users and API keys and compare effective grants.
  During operational acceptance after deployment, verify login, unlock and
  WebAuthn second factor with the [physical YubiKey procedure](ACTIVE24_YUBIKEY_3.10.md)
  in Safari and Firefox. Automated WebAuthn regression tests are required before
  release. The physical test is part of operational acceptance.
- Verify global audit history, object histories and the audit seal. Check all
  six migrations in the journal and confirm they run only once across a restart.

## Application archive compatibility

The migration was accepted with the following archive limitation (D06.03).
A 3.9.1 application archive imports into 3.10. The older archive omits original
numeric CA and certificate IDs, so the restore can allocate new ones. Audit
entries whose historical references cannot identify the original object remain
in global audit and are marked `foreign_resource`. The filtered history of a
particular local object excludes them by default. The audit API can include them
for investigation using `include_foreign=true`. Inspect restore warnings and
verify the chain with the original audit key when continuity is required.
Audit history is an optional application-export section. Enable it when taking
an archive for that purpose. A 3.10 archive supports live CA and certificate ID
continuity on replacement restore. Published CRL/KRL and cached OCSP responses
can be regenerated from persisted state. Preserve any separate HSM token and
configuration storage. For exact pre-upgrade object and audit linkage, restore
the complete pre-upgrade recovery set and perform a direct upgrade.

## Audit evidence after restore and key rotation (D06.04)

The owner accepted the audit coverage limitation for 3.10. A successful
chain verification can coexist with unverifiable historical object links.
Coverage depends on the active audit key and the evidence available for
each row. Rows under a retired key or from an archive without sufficient
proof can remain unverifiable. Repeated restores preserve evidence that can
already be authenticated for the same record under the active key.

The audit verification response reports `protection.foreign_resource_status`
for the selected range. `verified` means every row in that range was checked
with the active audit key and matched its authenticated marking record.
`unverifiable` means coverage is incomplete or the key is unavailable.
`broken` means the verifier reported an integrity error. The response includes
checked and unverifiable counts. A chain can remain intact after key rotation
while older flags are unverifiable. A resource-specific history is a database
filter. For evidence of an object association, use the verification result for
the relevant range and review the global audit when coverage is incomplete.

The audit screen reports incomplete object-link verification separately
from chain integrity. The ordinary object history shows filtered entries.
That list alone does not establish their cryptographic integrity.

### Future proposal for audit key rotation

A future rotation procedure could verify existing evidence with the outgoing
key before retirement. The incoming key would confirm only the verified
records and their object-link states. Existing seals would stay intact,
and ranges without proof would remain unverifiable. The proposal requires
a separate review of the evidence format, concurrency, interrupted rotations,
retention and restore. Implementation is outside G06.

## Rollback

1. Stop all 3.10 writers and preserve the failed candidate's volumes separately
   if they are needed for diagnosis.
2. Restore the original database and matching data and config volumes from the
   verified pre-upgrade recovery set. Restore PostgreSQL into an empty database
   with the required ownership and extensions. Check file ownership and
   encryption and audit key availability.
3. Start the recorded 3.9.1 image digest against the restored data. Verify health,
   login, PKI fingerprints, audit seals and authorization against the original
   inventory before restoring service. Starting 3.9.1 over a database already
   migrated by 3.10 is outside the verified rollback path.
