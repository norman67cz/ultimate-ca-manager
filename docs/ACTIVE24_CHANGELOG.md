# ACTIVE24 fork changes

Upstream release notes remain in [CHANGELOG](../CHANGELOG.md).

## [Unreleased]

### Local upstream 3.12 candidate (G08.02)

- Merge upstream v3.12 history into the isolated ACTIVE24 branch; add CA import race regressions and safe ACTIVE24 retry diagnostics. This is a local candidate, not an approved release.
- Prepare the [direct 3.10.0 → 3.12 upgrade and rollback plan](ACTIVE24_UPGRADE_3.12.md). Production publication remains disabled; full qualification and owner approval remain pending.

### Changed

- Implement the owner-approved origin-based release policy: retain complete scanner reports, record ordinary external HIGH findings without individual exceptions, require exact-image owner decisions for CRITICAL, and compare production with the same fresh database. No distribution or application changes.
- Prepare the owner-approved CVE-2026-60002 warning for Active24 3.9; the vulnerability remains present and will be addressed through Debian stable. Production publication remains disabled.

- PR #10 merged on 2026-12-18: standard Debian stable runtime selection is restored, with UID 1000/GID 998 retained. The curl/global-pip proposal remains unmerged. Document the thin-fork maintenance baseline and retain fail-closed evidence validation; no production image is published.

- Return OpenSSH to the standard Debian stable package selection following upstream UCM #505. Remove the temporary backports source and explicit sysusers dependency; retain UID 1000/GID 998 reservation before package installation. The unmerged curl/global-pip proposal in PR #9 is retired. This reduces distribution divergence; it does not mark remaining vulnerabilities fixed or bypass the image security gate.

- Reserve the existing UCM UID 1000 and GID 998 before runtime package installation, preserving access to existing group-owned volumes without changing their ownership.

- Integrate upstream UCM 3.9 (`2b613b74c01cacf93d8b944d0e2ae1d0a277d653`) with four separate fork patches and preserved upstream history. No fork-owned dependency updates or schema migrations. Approved next image tag: `active24-v3.9.1`. Publication is pending.

- ACTIVE24 fork CI: documentation/standard/full-regression profiles, an immutable release candidate with blocking regression, image scan and smoke gates, and shared portable validation/build scripts. Upstream package/RC publication is owner-gated; branch protection is active; production publication remains disabled pending release acceptance.

### Fixed

- ACTIVE24 fork: WebAuthn authentication respects the server timeout (60 seconds by default), with a two-second abort grace period, for login, session unlock and security-key second factors. Hardware-key PIN entry is no longer interrupted after 12 seconds; localized messages distinguish a known timeout from interruption and ambiguous browser cancellation.
- ACTIVE24 fork: DNS validation failures (HTTP 422) now include bounded, redacted API validation messages in renewal errors and logs instead of discarding the reason for refusal.
- ACTIVE24 fork: Local ACME returns the issuing CA's CA/Browser Forum rejection for short DNS names before applying the private-domain FQDN rule; bare names remain refused outside that mode.

### CI/CD operational acceptance

- Separate OCI index, platform manifest and config identities; bind evidence to a complete run and first attempt; reject shared release caches; gate frontend and Python/OS scanner coverage.
- Publish only the version tag after validation. The former automatic SHA alias is discontinued to avoid a two-tag partial publication. SEC-02 owner compensation and SEC-05/06 operational acceptance are recorded in ACTIVE24_CI_ACCEPTANCE.md; production publication remains disabled for release-specific acceptance.
