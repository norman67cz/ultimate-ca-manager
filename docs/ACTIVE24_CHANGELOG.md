# ACTIVE24 fork changes

Upstream release notes remain in [CHANGELOG](../CHANGELOG.md).

## [Unreleased]

### Changed

- Follow-up image security patch: select the official curl backport for CVE-2026-12064/CVE-2026-8458, refresh global pip for its vendored urllib3 fixes CVE-2026-97687/CVE-2026-97689, and remove the runtime's unused ensurepip bootstrap containing an older pip. Application requirements and security policy remain unchanged. The prebuilt UCM venv is preserved; creating a new pip-equipped venv with ensurepip inside the runtime image is no longer supported.
- The curl backport retains UCM's HTTP(S) health and transfer capabilities, but removes native curl RTMP/SMB/SMBS, NTLM and TLS-SRP support. Review administrator-supplied hooks using these features before upgrading. UCM's Python HTTP/NTLM, LDAP and Paramiko integrations are unchanged.

- Temporary image security patch: select the official Debian trixie-backports OpenSSH GSSAPI client and its shared tools to address CVE-2026-60002. Apart from explicitly selected security backports and their dependencies, runtime packages retain the stable suite; no application requirements or CI security exceptions change. This patch is separate from the completed CI/CD optimization.

- Reserve the existing UCM UID 1000 and GID 998 before runtime package installation, preserving access to existing group-owned volumes without changing their ownership.

- Integrate upstream UCM 3.9 (`2b613b74c01cacf93d8b944d0e2ae1d0a277d653`) with four separate fork patches and preserved upstream history. No fork-owned dependency updates or schema migrations. Proposed next image version: `active24-v3.9.0`, not published.

- ACTIVE24 fork CI: documentation/standard/full-regression profiles, an immutable release candidate with blocking regression, image scan and smoke gates, and shared portable validation/build scripts. Upstream package/RC publication is owner-gated; branch protection is active; production publication remains disabled pending release acceptance.

### Fixed

- ACTIVE24 fork: WebAuthn authentication respects the server timeout (60 seconds by default), with a two-second abort grace period, for login, session unlock and security-key second factors. Hardware-key PIN entry is no longer interrupted after 12 seconds; localized messages distinguish a known timeout from interruption and ambiguous browser cancellation.
- ACTIVE24 fork: DNS validation failures (HTTP 422) now include bounded, redacted API validation messages in renewal errors and logs instead of discarding the reason for refusal.
- ACTIVE24 fork: Local ACME returns the issuing CA's CA/Browser Forum rejection for short DNS names before applying the private-domain FQDN rule; bare names remain refused outside that mode.

### CI/CD operational acceptance

- Separate OCI index, platform manifest and config identities; bind evidence to a complete run and first attempt; reject shared release caches; gate frontend and Python/OS scanner coverage.
- Publish only the version tag after validation. The former automatic SHA alias is discontinued to avoid a two-tag partial publication. SEC-02 owner compensation and SEC-05/06 operational acceptance are recorded in ACTIVE24_CI_ACCEPTANCE.md; production publication remains disabled for release-specific acceptance.
