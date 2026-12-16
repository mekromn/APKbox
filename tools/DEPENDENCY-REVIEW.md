# Mandatory dependency-impact reviewer

`dependency_review.py` implements the [December 11 mandatory gate](https://github.com/mekromn/APKbox/issues/8#issuecomment-7635491439) before cleanup recommendations. Recovery, provenance and chunk reuse remain useful evidence, but do not grant cleanup eligibility on their own.

The reviewer returns `KEEP` unless every required assessment is complete, consistent, current and bound to the exact candidate. A fully assessed ordinary duplicate can return `ELIGIBLE_FOR_REVIEW`. Both results always have `deleteAuthorized: false`. The module does not transfer, move, modify, export or delete files. Its CLI only reads JSON and writes the result to stdout.

## Integration

- `library_migration.receipt` remains a whole-byte round-trip proof, explicitly marked `cleanupDecision: "KEEP"`, `recommendationEligible: false`, and `dependencyReviewRequired: true`.
- PR #7's `migration_guard.audit_replicas(..., dependency_assessment=...)` retains its actual whole-file SHA/length and provenance verification. It now reports `dependencyReview`, `cleanupDecision` and `recommendationEligible`. No assessment means KEEP, even when both copies verify. A complete assessment must name the same provider/account/backup/readback/hash/length tuples actually checked by the function.
- The native MCP server exposes `apkbox_cleanup_review(candidate, assessment=None)`. Verification, range reads, materialization and storage statistics cannot substitute for this assessment. No deletion tool is added.
- DW Space uses the same contract and shared regression vectors. Hash groups and storage estimates remain observations. Rows without the required assessment remain KEEP.
- The Android disk scanner has no authoritative completed-review source. Its hash match remains informational; the inspection UI and legacy path-only deletion API stay blocked until a verified review flow is wired. A Python/MCP report is not automatically imported into Android.

### PR #7 provenance adapter

The recovery adapter preserves the complete original provenance in its receipt.
Its required fields remain `originalNames`, `libraryFileId`, `libraryPath`,
`buildLabels`, `featureNotes`, `testResults`, `rollbackContext`, `sourceRevision`,
`sourceFiles`, `historicalVersionsVerified`, and `partialInspectionVerified`.
The supported optional fields are `libraryVersionId`, `libraryRevision`,
`originalIds`, `originalLinks`, `aliases`, `roles`, `holds`,
`excludedFromCleanup`, and `conflicts`.

Any additional provenance field adds an authoritative KEEP hold. Fields such as
`protected`, `dependencyState`, prior cleanup decisions and deletion flags cannot
be silently dropped while the adapter selects supported candidate fields. The
receipt retains their values for investigation; whole-byte verification still
occurs. If both Library revision fields are present, they must agree in value and
JSON type (exact numeric integer spellings are equivalent). A conflict forces
KEEP even when the assessment matches one of the two values. `sourceRevision`
continues to identify source code and is never substituted for a Library revision.

## Candidate and assessment

Input is `{"candidate": {...}, "assessment": {...}}`. Candidate values come from the authoritative current inventory. Never fill missing source identity or history from the submitted assessment or a guessed filename match.

| Candidate field | Requirement |
| --- | --- |
| `id` | Exact nonempty current source identity. |
| `revision` | Nonempty immutable revision string or nonnegative integer version, including zero. Numeric `0` and string `"0"` are distinct. |
| `sha256`, `sizeBytes` | Whole-file 64-hex SHA and integer length, within JavaScript's safe integer range. |
| `name`, `originalNames` | Current name and nonempty list of known historical names. |
| `originalIds` | Nonempty historical source/backing identity list. |
| `aliases`, `originalLinks` | Explicit arrays of all known aliases and original direct links. Empty means established absence, not missing investigation. |
| `path` | Preserve the exact path when supplied by the source. |
| `roles`, `holds`, `excludedFromCleanup`, `conflicts` | Optional authoritative restrictions. Protected/unknown roles, nonempty or malformed holds/conflicts, and any exclusion value other than literal false force KEEP. |

Only these candidate fields are accepted. Unknown fields such as `protected`,
`dependencyState` or a prior `cleanupDecision` force KEEP. An inventory adapter
must normalize authoritative restrictions into `holds`, `roles` or `conflicts`;
it must not silently discard them while selecting the supported identity fields.

The assessment schema is `apkbox-dependency-impact/v1`. Its `artifact` contains exactly `id`, `revision`, `sha256` and `sizeBytes`, matching the candidate. `reviewedAt` and `expiresAt` use ISO timestamps with explicit timezone. Reviews have at most a 30-day validity window. Recovery readbacks must be no older than 30 days at review, and must precede the review. At most five minutes of future clock skew is allowed. Changed revisions, missing or impossible dates, expired reports and old recovery proofs stay KEEP.

Assessment objects reject unknown fields at every defined level. A typo or an unsupported contradictory field such as `status: "clear"` plus `conflicts` or `required: true` cannot silently pass. Future extensions need a deliberate schema/consumer update.

`scope` is exactly `{inScope: true, evidenceRefs: ["..."]}`. This permits assessment only; it does not authorize deletion or override an existing hold.

### Functional checklist and roles

All eleven `checks` entries are mandatory:

| Check | Cross-reference |
| --- | --- |
| `projectHistory` | Project decisions and actual build/test history. |
| `pinnedToolchain` | Pinned SDK, NDK, compiler and other toolchain versions. |
| `externalFailures` | Actual external download, source or service failures. |
| `ciScripts` | Build and CI inputs, including scripts not currently executing. |
| `offlineRecovery` | Offline operation and recovery role. |
| `sourceDependencies` | Source and reproducibility inputs. |
| `signingDependencies` | Signing and release dependencies. |
| `modelDependencies` | Model and inference dependencies. |
| `rollbackMilestones` | Known-working, rollback and diagnostic builds. |
| `agentAccess` | Practical access from a fresh agent/session. |
| `originalLinks` | Historical identities, direct links and link impact. |

Each check is exactly `{status: "clear", rationale: "...", evidenceRefs: ["..."]}`. References must identify actual supporting evidence. Unknown, conflicting, required, missing, truthy booleans and unsupported statuses all keep the artifact. There is no unchecked “not applicable” bypass.

Explicit `roles` may contain `runtime-critical`, `toolchain-offline-fallback`, `rollback`, `source-reproducibility`, `recovery`, `test-evidence`, or `ordinary-duplicate`. Only ordinary duplicates can qualify. A report cannot replace protected authoritative roles with a more optimistic classification.

### Independent recovery

`recovery` contains `independence` and `replicas`. Independence is `{status: "verified", evidenceRefs: [...]}`, documenting real provider, account and failure-domain independence. At least two replicas are required. Each must have:

- Nonempty `provider`, `account`, `failureDomain`, `backupId` and `readbackRef`.
- Literal `offDevice: true` and `wholeFileVerified: true`.
- Exact candidate `sha256` and `sizeBytes`, plus actual `verifiedAt`.
- `restore: {status: "verified", freshEnvironment: true, usable: true, evidenceRefs: [...]}`.
- `metadata` and `standaloneExport`, each `{status: "verified", evidenceRefs: [...]}`.

Provider/account/failure-domain/backup identities must be distinct. OpenAI, ChatGPT, Library, DW Space and Sites aliases normalize to one provider family. Relabeling the same account's Library and Site does not make independent recovery. Strings alone do not prove independence: references must document the actual retained copies and practical restore checks. Metadata evidence must concern this artifact, source revision and recovery copy. Ordinary standalone export, retained dependencies and restore usability must all be verified.

### History and links

`preservation` must retain `originalNames`, `originalIds`, `aliases`, `originalLinks`, and `path` when supplied. Canonical candidate name/id must be included too. It also requires:

- `history` and `context`, each `{status: "complete", evidenceRefs: [...]}`, covering required versions, dates, labels, build decisions, tests, dependencies and rollback context.
- `agentAccess` and `partialInspection`, each `{status: "verified", evidenceRefs: [...]}`.
- `directLinks: {afterRemoval: "unchanged" | "breaks", evidenceRefs: [...]}`. If links break, literal `breakageAccepted: true` and a nonempty `acknowledgementRef` are required.

Native ChatGPT Library links must record `afterRemoval: "breaks"`. A resolver or retained alias index cannot redirect those URLs. Historical links remain in provenance even if changed access is accepted. That acknowledgement still does not authorize a Trash batch.

## Protected archives

The [NDK hold](https://github.com/mekromn/APKbox/issues/8#issuecomment-7635464059) is unconditional in this schema:

| Original volume | Recorded bytes |
| --- | ---: |
| `android-ndk-r28c-linux(1).z01` | 256,000,000 |
| `android-ndk-r28c-linux(1).z02` | 256,000,000 |
| `android-ndk-r28c-linux(1).zip` | 210,261,504 |

The pinned version is r28c / 28.2.13676358. The complete official ZIP's policy-recorded SHA-256 is `dfb20d396df28ca02a8c708314b814a4d961dc9074f9a161932746f815aa552f`. The reviewer recognizes the pinned version in current names, paths and historical aliases, including encoded names, and recognizes that whole-archive hash. Public download availability cannot waive this offline fallback. A future authorized migration requires separate policy work and exact independent recovery; `inScope: true` cannot enable it here.

The six previously excluded delivery ZIPs remain out of scope. The policy does not give their names, so the implementation does not invent filenames. Supply their authoritative hold/exclusion records. Missing assessment or scope evidence already defaults to KEEP.

## Usage and verification

```bash
python3 tools/dependency_review.py request.json
python3 tools/dependency_review.py < request.json
```

Exit zero means only `ELIGIBLE_FOR_REVIEW`; exit 2 means KEEP or invalid input. Invalid JSON, duplicate keys and non-finite values produce JSON KEEP results. No command accepts a deletion target, approval switch or destination.

`fixtures/redundant-apk-review.json` is a complete synthetic request. The shared `fixtures/dependency-review-v1.json` vectors cover the ordinary-duplicate pass and fail-closed NDK/model/source/signing/rollback/recovery/test-evidence cases. Dates are fixed for deterministic tests; example reports may deliberately be expired when used later. These fixtures certify no actual user artifact or backup.

```bash
python3 -m pytest -q tools/test_dependency_review.py tools/test_library_migration.py
PYTHONPATH=tools:tools/agent_vault:tools/agent_vault/native_integration python3 -m pytest -q tools/agent_vault/native_integration skills/apkbox-agent-vault/tests
```

The gate validates the supplied evidence contract. It does not authenticate references, perform a provider outage, run an Android build or execute the restore described in an evidence record. Those facts must already have been independently checked. Hash reconstruction and a complete report alone are not absolute continuity.
