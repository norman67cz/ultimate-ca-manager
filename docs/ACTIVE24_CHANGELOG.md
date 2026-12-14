# ACTIVE24 fork changes

Upstream release notes remain in [CHANGELOG](../CHANGELOG.md).

## [Unreleased]

### Changed

- ACTIVE24 fork CI: documentation/standard/full-regression profiles, an immutable release candidate with blocking regression, image scan and smoke gates, and shared portable validation/build scripts. Upstream package/RC publication is owner-gated; branch protection and production publication remain pending explicit activation.

### Fixed

- ACTIVE24 fork: WebAuthn authentication respects the server timeout (60 seconds by default), with a two-second abort grace period, for login, session unlock and security-key second factors. Hardware-key PIN entry is no longer interrupted after 12 seconds; localized messages distinguish a known timeout from interruption and ambiguous browser cancellation.
- ACTIVE24 fork: DNS validation failures (HTTP 422) now include bounded, redacted API validation messages in renewal errors and logs instead of discarding the reason for refusal.
- ACTIVE24 fork: Local ACME returns the issuing CA's CA/Browser Forum rejection for short DNS names before applying the private-domain FQDN rule; bare names remain refused outside that mode.

### CI hardening in progress

- Separate OCI index, platform manifest and config identities; bind evidence to a complete run and first attempt; reject shared release caches; gate frontend and Python/OS scanner coverage.
- Publish only the version tag after validation. The former automatic SHA alias is discontinued to avoid a two-tag partial publication. Production publication remains blocked pending policy and registry authorization acceptance.
