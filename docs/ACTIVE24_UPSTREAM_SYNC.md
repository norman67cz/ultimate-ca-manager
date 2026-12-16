# Maintaining the ACTIVE24 fork

The upstream base of deployed ACTIVE24 3.8.3 is UCM 3.8 commit
`42fc09d2180ea469f58fe53efa81df308bc98524`. Fork main at the start of this work is
`3d2542dd3e2487b967a96d9b8840df33af72743c`. A newer remote main is not the base of
an already deployed release. Record both explicitly.

## Patch ownership

| Patch | Purpose and integration points | Removal condition |
|---|---|---|
| ACTIVE24 DNS | Independent provider module and tests; two-line registry registration; cleanup failure propagation in ACME client; upgrade test | Upstream ships equivalent provider and exact-value cleanup/error behavior |
| Private Local ACME namespaces | Local ACME FQDN policy in `backend/api/acme/acme_api.py`, EAB suffix matching in `backend/models/acme_models.py`, corresponding tests | Upstream supports the same suffix policy without weakening CABF refusals |
| Temporary WebAuthn fix | Frontend assertion timeout, localized errors, login/lock/2FA tests | Upstream removes both short deadlines and passes the existing regression tests |
| Distribution adapter | Source-built frontend stage and OCI labels in existing Dockerfile, `.dockerignore`, fork workflow/scripts and documentation | Equivalent upstream mechanism can produce the same tested ACTIVE24 image |

Application dependencies and runtime base images remain upstream-owned. Do not copy
the Dockerfile or dependency manifests into a parallel distribution. A dependency
update needs its own security/compatibility assessment; a failing scan remains a
release blocker while awaiting the upstream fix.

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
4. On a new local integration branch, assemble logical commits using path-limited
   diffs from the old upstream base. Check that their combined tree equals the
   intended fork tree before rebasing. This is a new integration history, never a
   force rewrite of published main, review branches or release tags.
5. Rebase that local stack with `git rebase --onto NEW_UPSTREAM OLD_UPSTREAM`.
   Inspect every conflict. Never resolve application, crypto, authentication or
   database conflicts by blindly taking one side. Preserve upstream release notes.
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
   by a successful local rebase or by an application test result.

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
