# Active24 3.9 — release preparation

Approved release tag: `active24-v3.9.1`. **Not published.** Production publication
remains disabled pending final approval of the tested candidate's exact digest.

Based on upstream UCM 3.9 (`2b613b74c01cacf93d8b944d0e2ae1d0a277d653`), retaining
ACTIVE24 DNS-01, private Local ACME namespaces, the WebAuthn timeout fix while still
needed, and the isolated Active24 CI/CD layer. Standard Debian stable packages are
retained. UCM UID 1000/GID 998 are reserved before runtime package installation to
preserve existing volume permissions. No fork-owned dependency backports or new
schema migrations are introduced by this policy change.

**Known security issue – CVE-2026-60002 (OpenSSH)**

This release retains the Debian stable OpenSSH package. Built-in SSH certificate deployment uses Paramiko; however, installations using custom ACME DNS hooks that invoke the OpenSSH client may be affected. Administrators should review such hooks. The fix will be incorporated through a subsequent Debian package update.

The owner accepted this risk for the proposed 3.9 release on 2026-12-18. It remains
a CRITICAL scanner finding, not a fixed vulnerability or a blanket false positive.
The final approval must bind the acceptance to the actual image digest and installed
OpenSSH version, with a maximum validity of 14 days. The previously assessed stable
package was `1:10.0p1-7+deb13u4`; a fresh candidate inventory remains authoritative.

Retain the complete unchanged scanner reports for this release. After the owner's final
review, archive the verified decision document and the generated
`risk-summary.json`, including all external HIGH findings, available fixes and
comparison with production using the same database. The previous frozen-database
comparison counted 27 candidate identifiers (1 CRITICAL and 70 HIGH occurrences)
versus 28 in 3.8.3 (1 CRITICAL and 72 HIGH occurrences), with no new identifiers.
These are historical comparison results, not a fresh release scan or an approval
of future images. Individual component/applicability analyses remain separate from
risk acceptances. Ordinary external HIGH findings remain visible under the approved
[origin-based policy](ACTIVE24_RELEASE_RISK_POLICY.md). The previous Git tag
`active24-v3.9.0` records the failed publication attempt and is kept as historical evidence.

Use the existing [upgrade and rollback instructions](ACTIVE24_UPGRADE_3.9.md), preserve
persistent volumes and their ownership, and take a verified backup before upgrade.
Do not treat rollback to 3.8.3 as remediation of vulnerabilities it also contains.
