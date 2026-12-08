# ChatGPT Library → APKbox: lossless migration design

## Goal
Reduce ChatGPT Library quota consumption while preserving exact APK bytes, source/build lineage, and future agent access through APKbox and the private Continuity relay.

## Current verified constraints (2026-12-08)
- APKbox already deduplicates content-defined chunks across an entire vault and reconstructs exact APK bytes.
- Continuity runtime state under `apkbox-relay` advertises `PROJECT_LIST`, `APK_LIST`, `APK_INSPECT`, and `APK_PULL`.
- Current advertised command list **does not contain an archive-only `APK_IMPORT_URL` / `APK_IMPORT_STREAM`**. `APK_INSTALL_URL` is install-oriented and requires device approval; do not repurpose it for bulk archival.
- The latest visible device state had `lastSeenEpochMs=1788597968389` (2026-09-05): stale. Re-discover fresh state before any runtime request. Follow the authoritative `mekromn/Continuity:skills/apkbox-remote-bridge/SKILL.md` first.
- ChatGPT Library deletion must never be inferred from an import or a matching title alone.

## Implementation stages
1. Add an archive-only, durable, resumable `APK_IMPORT_URL` or stream ingest operation to APKbox on device, with exact expected SHA-256, project selection, optional source provenance, and a stable `apkRecordId` response. Avoid installing or executing the artifact.
2. Add authenticated input transport to avoid public links for private APKs. Reject temporary/expired URLs safely; never include credentials in logs, receipts or relay files.
3. Add controller workflow: materialize the original Library file; compute SHA-256; import into APKbox; query the record; perform `APK_PULL`; reconstruct independent bytes; verify SHA-256 and length with `tools/library_migration.py`; save the receipt back to durable metadata.
4. Preserve human-readable project/revision identities, original Library file ID/path, version history, signing fingerprint, feature/bug lineage, and direct APKbox retrieval information. Prefer index aliases without redundant APK storage.
5. Retain independent full backups or another durable off-device copy of the APKbox vault. A phone-only vault does not constitute guaranteed long-term recoverability.
6. Only after successful device import, independent readback, receipt upload, and durable backup validation may a specific Library source file become a **candidate for separate user-approved Trash action**.
7. After any cleanup, verify every retained source index and perform sampled restore exercises. Never purge unique sources, signing keys, or working rollback builds.

## Failure handling
- Missing/expired device state: no migration request; no deletion.
- Missing `APK_IMPORT_*` capability: no migration request; no deletion.
- Reconstructed SHA-256 mismatch: fail closed and retain original.
- Missing retrieval receipt/record: retain original.
- Missing durable off-device backup: retain original.
- Bridge interruption: check job status and resume using documented durable job semantics; never repeat starts blindly.
- Storage pressure: process one build at a time, never stage unbounded temporary artifacts.

## Verification gate
```bash
python -m pytest -q tools/test_library_migration.py
python tools/library_migration.py --source original.apk --recovered independently-recovered.apk \
  --library-id LIBRARY_FILE_ID --apk-record-id APKBOX_RECORD_ID \
  --retrieval-proof CONTINUITY_PULL_JOB_ID --receipt receipt.json
```

The resulting receipt deliberately has `deleteAuthorized: false`; it verifies only the local round-trip and cannot by itself certify ongoing vault availability or authorize cleanup.


## Six non-negotiable migration safeguards (adopted 2026-12-08)

1. **Exact original artifact identity:** Preserve original signed APK bytes and full-file SHA-256; never treat matching names, package IDs, signatures or version codes as byte identity.
2. **History without omission:** Retain all original filenames, historical labels, feature notes, test results, previous-file revisions, rollback context, signing fingerprint, project mapping, source code and associated model assets. No guessed substitutions.
3. **Portable export:** APKbox archive operations must support exporting an ordinary standalone, signed APK whose SHA-256 matches the input.
4. **Independent recovery:** No migration retirement candidate without at least two distinct off-device failure domains/provider accounts and separately read-back, byte-verified APK exports. A single phone or single storage account is not sufficient. `tools/migration_guard.py` checks declared account/provider differences and actual readbacks; those labels must also be independently verified by the operator.
5. **Partial inspection:** Ability to inspect APK metadata and extract individual ZIP entries without reconstructing the full APK; per-chunk verification is mandatory, but must never masquerade as a full-file SHA-256 check when only some chunks were read.
6. **Never delete automatically:** No migration command may delete ChatGPT Library content. Even fully verified receipts use `deleteAuthorized: false`. Exact old Library URLs may fail after Trash; no fully unchanged-link guarantee exists unless the platform supports transparent aliasing. Explicit permission for each specific cleanup batch remains necessary.

### Zero-loss interpretation
- **Zero binary/history loss:** Possible in principle with verified independent redundant backups, full provenance and portable export, subject to tested systems.
- **Zero URL/link/availability disruption everywhere:** Not guaranteed when a ChatGPT Library file is moved to Trash. A recovery index is not a transparent redirect. For projects requiring original ChatGPT link continuity, leave those files active.
- **No new Library growth:** Once the external ingestion/backup pipeline is deployed and verified, store future build bytes in APKbox, retaining compact searchable references in ChatGPT instead of duplicate standalone APK uploads.
