# APKbox archive-only ingestion and direct agent recovery

This feature is built on `feature/screen-agent` so it retains the current private Continuity v7 bridge, exact-source resolver and durable job engine. It does not expose a public Android HTTP server or bypass user approval.

## Archive a monolithic APK (candidate; deploy before using)

Use `APK_ARCHIVE_URL` only **after a fresh device state** advertises the command. The current 2026-09-05 device state is stale and does **not** advertise it. This feature branch is not live merely because the code exists in GitHub.

```json
{
  "schema": 7,
  "id": "archive-camera-unique-001",
  "type": "APK_ARCHIVE_URL",
  "downloadUrl": "https://trusted.example/path/to/exact.apk",
  "expectedApkSha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "saveToProject": true,
  "projectName": "Pixel Camera",
  "displayName": "original-build-name.apk",
  "archiveTitle": "Version/feature label",
  "libraryFileId": "ORIGINAL_LIBRARY_FILE_ID",
  "libraryPath": "/original-build-name.apk",
  "archiveDescription": "Original Library file ID, path, source commit and test notes",
  "reason": "Preserve a verified APK without installing it"
}
```

The example SHA is a placeholder, **not** a usable real build digest. The controller must substitute the SHA-256 independently calculated from the source bytes.

Security and durability:
- HTTPS is required. The exact expected SHA-256 is mandatory.
- Fresh local approval is mandatory for vault mutation.
- `autoLaunch` and `allowDowngrade` are rejected for archive-only operation.
- First reuse a proven exact local source (content-addressed cache, installed exact APK, or existing APKbox vault record). Download over HTTPS only as necessary.
- Upload and import are durable jobs. On interrupt, inspect `JOB_STATUS` then use an approved `JOB_RESUME`; never blindly retry the start.
- After archive import, APKbox replays the record through `LibraryStore.streamApk`, which checks its complete SHA-256. No Android PackageInstaller path is reached.
- The result carries `apkRecordId`, project ID, verified SHA, and `retrievalCommand=APK_PULL`.
- **A successful import does not authorize removing the original Library file.**

For authentication, use only approved APKbox encrypted build-source credentials or private sources; never place access tokens in `downloadUrl`, source manifests, or project notes.

## Direct agent access from an APKbox master backup

If an independent, current `APKBOX_BACKUP_V1` ZIP exists in the agent's accessible working environment, recover exact APK bytes without waking the phone or pushing binary chunks through GitHub:

```bash
python tools/apkbox_vault_direct.py --backup /trusted/APKbox-master.zip --list
python tools/apkbox_vault_direct.py --backup /trusted/APKbox-master.zip --search "Camera R42"
python tools/apkbox_vault_direct.py --backup /trusted/APKbox-master.zip \
  --record-id RECORD_ID --output /tmp/verified.apk
```

The reader uses `backup.json`, `vault/library.json`, `vault/manifests/<record>.apkm`, and `vault/chunks/<sha-prefix>/<sha>.chunk`, matching the Android `VaultBackupManager` format. It reads only the selected record's chunks, verifies each chunk SHA-256 and the final APK hash, and publishes to a **new** destination atomically only on success. It cannot overwrite preexisting files. It never executes an APK and never authorizes deletion.

If no independent backup is available, use the live authenticated Continuity bridge: `PROJECT_LIST` / `APK_SEARCH` → `APK_INSPECT` → `APK_PULL`. The relay remains the fallback for device-only artifacts; the direct backup path bypasses relay transfer overhead and still provides exact-byte evidence.

### Not yet implemented

- Controller-native reading of ChatGPT private Library binaries into a trusted HTTPS/bridge ingestion source.
- Automated encrypted external backup synchronization and retention for APKbox vault.
- Live paired direct network endpoint from an agent to an Android phone. Do **not** expose one without mutually authenticated transport and local opt-in.
- End-to-end real-device verification and off-device disaster recovery for this feature.

## ChatGPT Library cleanup gate

A source APK becomes a *candidate* for separately approved Trash only after:
1. The exact Library file has been read and SHA-256 verified.
2. APKbox has returned a stable archive record ID with matching bytes.
3. An independent APK readback via `APK_PULL` **or** an externally stored vault backup restore has matched full SHA-256.
4. A separate off-device backup has been validated from a new vault/root.
5. A durable, searchable metadata receipt includes original Library path/ID, all build labels and metadata, recovery instructions, and source/bug lineage.
6. The user explicitly approves the exact Trash batch.

Never delete source code, signing keys, unique project assets, or old known-working builds simply because an archive contains similarly named files.


## Mandatory six-safeguard contract
- Exact SHA-256 original bytes and portable standalone APK export must remain available.
- Historical aliases, build features, `testNotes`, `rollbackContext`, `sourceRevision`, original Library IDs/paths, signing fingerprints and source references must survive deduplication. The archive provenance ledger stores them in the backed-up vault.
- Use at least two separately verified off-device backup accounts/providers. One phone is not sufficient.
- The offline reader can list or search builds and the partial reader can inspect/extract individual APK ZIP entries without full APK reconstruction. Partial extraction verifies referenced chunks and ZIP CRC, *not* the whole APK's SHA.
- No archive operation ever removes the original from ChatGPT Library; no background auto-trash. Migration guard requires evidence and outputs `deleteAuthorized: false` even on full success.
- Existing ChatGPT Library links cannot presently be redirected to APKbox. Do not promise completely unchanged link behavior after Trash. Keep links active until the user accepts any changed access workflow.

### Partial-entry access
```bash
python tools/apkbox_vault_partial.py --backup /trusted/vault.zip --record-id EXACT_ID --list-entries
python tools/apkbox_vault_partial.py --backup /trusted/vault.zip --record-id EXACT_ID --extract-entry AndroidManifest.xml --output /tmp/AndroidManifest.xml
```
