# ACTIVE24 release risk policy

Owner policy approved on 2026-12-18; this revision supersedes R05 for ordinary
HIGH vulnerabilities in external components. It changes release decisions, not
scanner severity, vulnerability data or upstream dependencies. L1–L4, the full
regression suite, image identity, Python parity and smoke requirements remain.
Production publication is disabled until final release approval.

## Origin and release decision

| Origin | HIGH | CRITICAL |
|---|---|---|
| A — external OS packages, native libraries, Python/Node dependencies, base image | Record every finding and fix availability in the register/release summary. No individual exception is required for ordinary external HIGH findings. Documented practical exploitation with significant impact requires an individual owner decision; until resolved it blocks. | Individual owner assessment. Proven exploitation or insufficient exposure evidence blocks. Documented low risk without a supported distribution fix may be accepted for at most 14 days. |
| B — upstream UCM source | Analyze every finding. Prefer an upstream fix; decide between a narrowly scoped fork fix, reporting/waiting upstream, or documented risk monitoring. No automatic acceptance of unassessed findings. | Same individual analysis; no scanner-policy shortcut. Any accepted genuine risk requires the applicable bounded owner decision. |
| C — ACTIVE24 changes | Fix proven HIGH vulnerabilities before release. | Fix proven CRITICAL vulnerabilities before release. |

Trivy package vulnerability reports cover category A. They do **not** constitute
a security review of UCM source. Only Debian, Python package and npm result types
are accepted by this collector; an unfamiliar result fails closed until its origin
is evaluated. Existing source/security tests remain mandatory and cannot be waived
by a dependency decision. The owner reviews B/C findings separately against the
exact source SHA and references that evidence in the final environment approval.
An unresolved exploitable finding or an unresolved proven HIGH/CRITICAL in our own
changes prevents that approval. Upstream findings require an individual written
analysis and disposition; an empty scanner result does not discharge this duty.

R01/R02 still block proven exploitation or inadequate evidence where individual
assessment is required. R03 corrections need proof of absence, an already applied
fix or scanner misidentification: low likelihood is not a correction. R04 retains
14 days for accepted CRITICAL risks. R05's 30-day ceiling applies where a genuine
HIGH risk is individually accepted; it is **not** required for ordinary A/HIGH.
R06 records new/changed findings against production and requires individual
assessment for CRITICAL and B/C HIGH/CRITICAL. New ordinary external HIGH findings
remain visible, including available fixes, without an automatic release block.
R07 rejects expired decisions; R08 requires reassessment when a fix/exposure changes;
R09 binds decisions to component/version and exact image; R10 reserves approval to
the authenticated repository owner. No automatic approval or renewal is implemented.

## Evidence and minimum implementation

`scripts/ci/scan-active24.sh` retains complete, unmodified Trivy JSON for all
severities, including unfixed findings and frontend development dependencies.
No ignorelist, severity rewriting or `ignore-unfixed` suppression is used.
Scanner exit zero means collection succeeded, **not** permission to publish.
Operational scanner errors, incomplete coverage and mismatched identities block.

The collector downloads one database, records its SHA-256 before/after scanning,
and scans both the candidate and the immutable linux/amd64 production baseline
with that same database and scanner. The baseline is the platform manifest of
`active24-v3.9.1`:
`sha256:691e5b8333ada48ea9ba6cc5704883bfb37e6c649cd8ba1a5ec0dac4743375e3`.
A baseline update is an explicit reviewed policy change after a new production
release. Runtime comparison is by CVE, component, installed version and severity;
changed paths alone do not imply a new CVE. The production image does not expose
its original frontend lockfile to this collector: frontend findings are explicitly
marked uncomparable and conservatively treated as new, never as absent in production.

`active24_scan.py` checks completeness and seals the original bytes with the
existing candidate/run evidence. The technical release gate rechecks that evidence.
The **final security decision executes inside the existing protected publisher,
before registry login or any write**. It uses `active24_risk.py`, then is checked
again in the publisher before staging and immediately before production write.
No new workflow, service, approval environment or secret is introduced.

A database must be less than 24 hours old and before its advertised NextUpdate;
the completed scan must also be less than 24 hours old. Future/inconsistent times,
missing production comparison, a different database, stale evidence or an expired
decision block publication. Waiting for approval never extends validity. A failed
release starts a new complete run; prior-run artifacts and partial reruns are not
accepted. Version equality is not a claim of bitwise reproducibility.

## Final owner approval

Use the existing `active24-production` review, with owner-only required reviewer,
admin bypass disabled and the existing owner-only repository-write compensation.
The publisher reads [GitHub's authenticated deployment review history](https://docs.github.com/en/rest/actions/workflow-runs#get-the-review-history-for-a-workflow-run)
using a read-only Actions token. GHCR still uses only the existing environment PAT.
An `approved_by` string in an artifact is not accepted as authentication.

After the scan and technical gate succeed, the owner reviews candidate evidence,
the source SHA, run/attempt, OCI root digest and security evidence hash. Prepare
the complete decision document below as compact UTF-8 JSON, at most 65,000 bytes.
Include only public scanner identifiers, structured decisions, opaque evidence
identifiers and their checksums. Treat Actions artifacts and workflow inputs as
public. Keep private assessments, operational notes and credentials outside GitHub.

From the authenticated owner account, dispatch the decision intake workflow on
the same approved main revision as the release. Preserve the exact bytes that
are hashed, including any final newline:

```bash
repo=norman67cz/ultimate-ca-manager
doc=release-decisions.json
test "$(gh api user --jq .login)" = norman67cz
doc_sha=$(sha256sum "$doc" | cut -d' ' -f1)
jq -n --rawfile decisions "$doc" --arg sha256 "$doc_sha" \
  '{decisions:$decisions,sha256:$sha256}' |
  gh workflow run active24-decision.yml --repo "$repo" --ref main --json
```

Open the completed, successful intake run. Verify its source SHA against the
candidate and select its sole `active24-release-decisions` artifact. Obtain the
numeric intake run ID and artifact ID from that run:

```bash
gh api "repos/$repo/actions/runs/$intake_run_id/artifacts?name=active24-release-decisions" \
  --jq '.artifacts[] | select(.expired == false) | {id,digest}'
jq -nc --argjson artifact_id "$artifact_id" --argjson artifact_run_id "$intake_run_id" \
  --arg sha256 "$doc_sha" '{schema:1,artifact_id:$artifact_id,artifact_run_id:$artifact_run_id,sha256:$sha256}'
```

Paste the resulting **short JSON** into the release run's existing Review
deployments dialog for `active24-production`. Use the **document** SHA-256 from
`sha256sum`, not the artifact API's ZIP digest. The owner must validate the
same document before approving. The reference stays below 200 ASCII characters
even with maximum-length IDs. Workflows cannot nominate another source URL.

The publisher verifies the authenticated owner and exact environment, then
resolves the artifact by numeric ID through the fixed GitHub repository. It
requires the approved intake workflow path, first successful dispatch on main by
the owner, exact source SHA and matching artifact/run/repository metadata. It
verifies the GitHub ZIP digest and the single archived document against the
owner-approved document hash before evaluating the document. The document still
binds to the release run and attempt, source, image, scan, and baseline. The
publisher checks the verified local receipt and document again before staging
and before the production write. Missing, deleted, expired, malformed or
mismatched evidence blocks publication. No new secret is needed.

The bundle fields are:

| Field | Required value |
|---|---|
| `schema` | `1` |
| `context` | Exact object from candidate.json: repository, source SHA, run ID, attempt and workflow SHA |
| `image_digest` | `candidate.json.oci.root_digest`, not merely the Docker config ID |
| `scan_sha256` | SHA-256 of security-evidence.json |
| `source_review` | `sha`, booleans `upstream_high_critical_analyzed`, `active24_proven_high_critical_fixed`, `no_unresolved_exploitable_findings`, plus `evidence_reference` and `evidence_sha256` |
| `decisions` | Individual decisions requiring approval; ordinary external HIGH needs no entry |

Each decision contains `finding` as the six-element array
`[report filename, result Type, result Target, CVE, PkgName, InstalledVersion]`,
`severity`, exact scanner `fixed_version` (empty if absent), `scope: public-image`,
`kind`, `exposure`, `assessed_at`, `expires_at`, and `evidence` with `reference` and
`sha256`. Times require a timezone. The assessment must follow the completed scan.
Set `new_finding_reviewed: true` for a new/uncomparable finding. All occurrences of
the same component/version in different report targets remain explicit.

- `kind: acceptance`: only documented `exposure: low` and `supported_fix: none`;
  at most 14 days for CRITICAL or 30 for a voluntarily individual HIGH decision.
- `kind: correction`: `exposure: not_applicable` and `correction_reason` equal to
  `component_absent`, `proven_fixed` or `scanner_misidentification`. This is a separate
  evidence-backed correction, not an accepted genuine vulnerability; review within
  30 days and on every changed image/scan.
- `kind: assessment`: a LOW/MEDIUM or required new-UNKNOWN assessment, never a substitute for a
  CRITICAL acceptance. All raw severities remain in the report.

The owner must distinguish an available **supported** Debian stable fix from a
fix that would require leaving that distribution profile. Even if Trivy lists no
fix, check the vendor/distribution advisory before approval. Changed fixed versions
or another scan invalidate the old bundle. UNKNOWN records remain unchanged in the complete report. The owner explicitly
approved non-blocking evidence for the 19 existing occurrences only when their
identity and fix state match the production baseline and no known circumstances require
stricter treatment. The comparison checks CVE, component, installed version,
severity and fix state; library locations must also match (OS target image names
may differ). The decision policy also pins fingerprints of exactly those 19 reviewed
occurrences. A newly disclosed UNKNOWN requires individual assessment even when
a newer database reports it in both production and the candidate. New, changed
or uncomparable UNKNOWN findings require an individual owner assessment. They cannot use an automatic exemption or a HIGH/CRITICAL risk
acceptance. Missing, invalid or incomplete scanner evidence still blocks.

After the protected gate succeeds, `publication-evidence-<run>-<attempt>`
includes `release-decisions.json`, `risk-review.json` and `risk-summary.json`, as
well as the available publication and registry verification records. The
publisher writes the original decision bytes after verification and uploads that
file directly. The document hash must agree with the authenticated approval
comment's `sha256`. Publication evidence is retained for 90 days. The separate
decision intake artifact is retained for 30 days.

Before retention expires, download the publication evidence and the candidate
scan and gate artifacts for the same run and attempt into the owner's audit
archive. Verify `sha256sum release-decisions.json` against the comment in the
authenticated release review and record the run, source SHA, image digest and
scan checksum with the archive. Keep the original ZIPs and JSON bytes. The
summary records each external finding, severity, version, available fix and
baseline comparison. Keep underlying analysis, operational details and secrets
in separate private records. The public decision document contains only
structured decisions and opaque evidence references with checksums.

## Expiry, monitoring and scope

Every release automatically checks expiry, database age, identity and changed fix
state; failures produce an explicit owner-directed error in Actions. The owner must
subscribe to workflow failure notifications and retain the evidence outside the
90-day artifact retention. This does not create a background reminder service:
calendar deadlines and monitoring an already running installation remain the
owner's responsibility. Expiry blocks further releases; it does not stop or change
an existing production container. No timer renews an acceptance.

Private-installation assumptions may inform a **private** assessment only. They
cannot be used as evidence that the publicly distributed image is safe for every
supported deployment. The owner confirmation dated 2026-12-18 is retained privately
with that scope; it is not an automated scanner correction. Public-image risk
assessment must include supported custom hook/admin use, not only built-in paths.

## Active24 3.9 preparation

Reuse the existing assessment of 27 HIGH/CRITICAL identifiers. All 27 concern
external components; 11 have previously documented component/applicability issues
and 16 concern components actually present. Those analyses are not silently
converted into scanner suppressions. The existing detailed register remains private.
Ordinary external HIGH findings now require release-summary visibility and fix
tracking, not new per-CVE exceptions or distribution backports.

The owner individually accepted CVE-2026-60002 on 2026-12-18 for Active24 3.9 and
approved the exact warning in [the release notes](ACTIVE24_3_9_RELEASE_NOTES.md).
This is not a claim of a fix or universal non-applicability. Its final operational
record must name the actual component/version, final candidate digest, fresh scan,
reference to that assessment, and an expiry no later than 14 days after the owner's
acceptance (2027-01-01 at the latest). A later scan/release cannot silently renew it.
No other individual risk acceptance or correction is activated by this change.

Final prerequisites remain: successful mandatory PR validation, approved integrated
source, complete release regression/build/smoke for the same SHA, current scan and
comparison, exact-image owner approval, and explicit authorization to enable
production publication. A successful policy unit test is not a production release.
