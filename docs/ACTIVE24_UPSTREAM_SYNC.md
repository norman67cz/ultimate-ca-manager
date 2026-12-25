# Maintaining the ACTIVE24 fork

The deployed ACTIVE24 3.10.0 release is based on upstream UCM v3.10.
UCM v3.12 is the target of the current isolated G08.02 integration candidate.
Record the deployed fork SHA, its upstream base and the candidate SHA separately.
A newer remote main does not change the base of an already deployed release.

Historically, ACTIVE24 3.8.3 was based on upstream commit
`42fc09d2180ea469f58fe53efa81df308bc98524`. Fork main at the start of
that work was `3d2542dd3e2487b967a96d9b8840df33af72743c`.

## Historical thin-fork checkpoint (2026-12-18)

PR #10 was squash-merged as `9e915cd27d1af9d039af8e4a9dd9ddb229580d9e`.
Its tree `20fe5c2ba2af5633035f61c939e3c6d154659d07` exactly matches accepted
PR head `63e71132656ecd43dba84ff77ceb6ac69e7f508f` (31 required CI jobs
successful). This establishes source-tree equivalence; it does not rebind the
candidate's provenance or release evidence to the squash commit. A future release
must satisfy the existing SHA-bound gate for its own approved source commit.

At this checkpoint the upstream base was UCM 3.9, commit
`2b613b74c01cacf93d8b944d0e2ae1d0a277d653`. The two fork-owned functional
features are ACTIVE24 DNS-01 and private Local ACME namespaces. Keep the temporary
WebAuthn compatibility fix, fixed volume identity and isolated Active24 CI/distribution
integration separately reviewable; they do not justify separate ownership of
upstream application dependencies.

The runtime now follows Debian stable. The OpenSSH backport is retired; PR #9's
curl/global-pip changes were closed without merge and its branch/test evidence
retained. Do not prepare additional distribution security overrides in this phase.
Prefer ordinary stable/security packages, upstream Python base refreshes and
upstream UCM releases. Verify actual installed copies, including global/venv pip
and ensurepip; a new tag or a smaller scanner count alone is not proof of a fix.

Review stable package advisories, the declared Python image and upstream UCM before
each proposed release. Record immutable revisions/digests, availability of a fix,
application exposure and compatibility evidence. Keep detailed risk decisions
private. The owner-approved [release risk policy](ACTIVE24_RELEASE_RISK_POLICY.md) separates
external dependencies from upstream and fork source findings without changing the
scanner reports. Ordinary external HIGH findings are recorded; CRITICAL require
individual assessment. The owner accepted CVE-2026-60002 for the proposed 3.9 release;
its exact-image record and final publication authorization remain required.
Production publication remains disabled.

## Patch ownership

| Patch | Purpose and integration points | Removal condition |
|---|---|---|
| ACTIVE24 DNS | Independent provider module and tests; two-line registry registration; cleanup failure propagation in ACME client; upgrade test | Upstream ships equivalent provider and exact-value cleanup/error behavior |
| Private Local ACME namespaces | Local ACME FQDN policy in `backend/api/acme/acme_api.py`, EAB suffix matching in `backend/models/acme_models.py`, corresponding tests | Upstream supports the same suffix policy without weakening CABF refusals |
| Temporary WebAuthn fix | Frontend assertion timeout, localized errors, login/lock/2FA tests | Upstream removes both short deadlines and passes the existing regression tests |
| Persistent volume identity | Reserve UCM UID 1000/GID 998 before installing runtime packages; add SoftHSM membership after installation | Upstream guarantees the same identity and existing-volume upgrade tests pass |
| Distribution adapter | Source-built frontend stage and OCI labels in existing Dockerfile, `.dockerignore`, fork workflow/scripts and documentation | Equivalent upstream mechanism can produce the same tested ACTIVE24 image |

Application dependencies, runtime base images and Debian stable package selection
remain upstream-owned. The OpenSSH backport from PR #8 is selectively removed;
the UID/GID guarantee is independent and retained. PR #9's curl/global-pip changes
are not integrated. See [upstream UCM #505](https://github.com/NeySlim/ultimate-ca-manager/issues/505).
This maintenance decision does not make vulnerable code safe or waive a failing
security scan. Production publication remains disabled.

During every synchronization, review each temporary patch independently against
upstream code, distribution versions and its removal condition. Remove obsolete
package selections and their now-unused apt sources together; retain unrelated
identity, data and functional fixes. Never revert a mixed commit wholesale.
Verify actual installed versions, KRL/HTTP capabilities and existing-volume
access in the resulting image. Compare scans using the same database, recording
actual vulnerabilities separately from application exposure and false detections.
A withdrawn patch need not imply an upstream security fix: record that distinction
explicitly. Do not copy dependency manifests or maintain parallel Dockerfiles.

Production exposure can be checked with the read-only procedure in
[ACTIVE24 runtime diagnostics](ACTIVE24_RUNTIME_DIAGNOSTICS.md).

Fork release notes live in [ACTIVE24_CHANGELOG](ACTIVE24_CHANGELOG.md); leave the
upstream `CHANGELOG.md` unchanged to avoid recurring release-header conflicts.

## Integration procedure

1. Verify a clean working tree or create an isolated clone. Preserve all uncommitted
   work and the previous release SHA. Fetch upstream without moving published tags.
2. Resolve the intended upstream release tag to its peeled commit and review its
   release notes. Do not infer the base from the current `upstream/main` pointer.
3. Inventory the complete diff from the recorded upstream base, including build,
   CI and documentation changes. Sort the two functional patches, temporary fixes
   and distribution adapter separately. Use the existing tests for each patch.
4. Start the isolated local integration branch at the approved fork commit.
   Merge the peeled upstream release commit with a standard merge commit.
   Verify that the fork commit is its first parent and the upstream commit its
   second parent. Keep published main, review branches and release tags intact.
5. Inspect every conflict and every auto-merged fork/upstream overlap. Resolve
   conflicts by preserving the agreed upstream and fork behavior, especially in
   authentication, audit, database and CI paths. Record independently reviewable
   adaptations in their own commits after the source integration.
6. Regenerate `.github/workflows/active24-tests.yml` with
   `python3 scripts/ci/generate-active24-workflow.py`, review its diff, then run
   the same command with `--check`. Keep upstream job definitions canonical;
   change only the small adapter when an upstream job contract changes.
   Check each patch's removal condition against upstream source and tests. Drop a
   temporary patch only after the equivalent behavior is demonstrated. An empty
   cherry-pick alone is not functional acceptance.
7. Run the existing upstream test/build commands and the focused ACTIVE24 tests.
   Run full regression for an upstream synchronization, including optional backend,
   PostgreSQL, authentication, browser and FIPS checks. Record SKIP/BLOCKED honestly.
8. Build once from the clean final integration commit. Require image and frontend
   security gates and smoke tests of that artifact. Record upstream SHA, fork SHA,
   patch inventory, policy revision, workflow run/attempt, archive checksum, OCI
   index/platform/config digests and required results.
9. Request publication/merge/release approval. No production publication is implied
   by a successful local merge or by an application test result.

## Local integration of upstream 3.12

The approved local source pair is ACTIVE24 G07.03h (`accdc599a97d983e47f012682316464169a1da2c`) and upstream v3.12 (`658fcdae5f828158a350e37066a440e7a36a476f`). The common base is upstream v3.11 (`ddb8ee630604f292fcb1c186f5c958b0ab1ad29d`). G08.02 uses a standard two-parent merge and keeps follow-up tests, ACTIVE24 transport changes and [upgrade planning](ACTIVE24_UPGRADE_3.12.md) in separate commits. The candidate must complete independent review and full qualification before any remote integration or release. D07.02 remains unapproved.

## Integration of upstream 3.11

The approved source pair for local integration is ACTIVE24 3.10.0
(`3a47dc49e85f2472654c29fe66e7eb2d548d24a1`) and UCM v3.11
(`ddb8ee630604f292fcb1c186f5c958b0ab1ad29d`). Upstream v3.10
(`0f65a102ed5497fa3274155953c129bb1b76411e`) is their merge base.
The fourth PostgreSQL app shard adds one authoritative Python inventory to
L3, for a total of 22. Browser E2E retains its 45-minute limit.

Qualify the final integration tree before a remote merge, production tag or
publication. A future security baseline update requires its own approval and
does not transfer per-release risk decisions.

## Current release-script constraints

Release archives use OCI layout and require Docker's containerd image store;
the build refuses the legacy store before building. The local verified runtime is
Docker 29.9.2. GitHub-hosted runtime compatibility remains an acceptance check.
No shared cache import/export is accepted; use an ephemeral Buildx builder.
Evidence schema 2 binds source, repository, policy SHA, run and attempt. Partial
job reruns are rejected: start a new complete workflow run. Only the version tag
is published; the former automatic SHA alias is discontinued. A failed network
response during the final registry write is ambiguous and requires read-only
inspection, never an automatic overwrite or deletion.

The publisher first verifies the same candidate in the separate
`ultimate-ca-manager-active24-candidates` staging package. Only then can it write
the production version tag. Both packages require explicitly approved ACLs;
authentication comes only from the protected production environment credential.
See the [publisher recovery procedure](ACTIVE24_CI.md#provoz-publisheru-a-zotavení).

The editable workflow-policy boundary and production GHCR access control require
separate configuration acceptance. Source assertions cannot replace those controls.
The publication enable flag must remain disabled until that acceptance completes.

## Integration of upstream 3.9

The stable tag `v3.9` resolves to `2b613b74c01cacf93d8b944d0e2ae1d0a277d653`.
Four path-scoped logical commits reconstructed the exact pre-sync fork tree
`d2be940e645fdef9510f3dcdfdc661595c50d826` from upstream 3.8 before rebasing.
The real rebase onto 3.9 completed without conflicts. ACTIVE24 DNS, private Local
ACME namespaces, the temporary WebAuthn fix, and the isolated CI/distribution layer
remain separate commits. Upstream 3.9 still contains the 10/12-second WebAuthn
limits and neither functional fork feature; none of those patches is obsolete.
The generated adapter was refreshed for upstream's updated CodeQL action pin.
The fork's policy-step integration test now derives its release line from VERSION
and still rejects a mismatched release line; its old fixed 3.8 expectation was stale.
Upstream requirements, Docker runtime base, migrations and release notes are kept.

The PR integration commit has the existing fork main and the rebased stack as
parents. Its tree must equal the rebased candidate tree exactly. This retains both
published fork history and the full upstream history, without force-pushing main
or squashing upstream commits. Merge this integration with a merge commit; do not
squash it. See [3.9 upgrade notes](ACTIVE24_UPGRADE_3.9.md).
