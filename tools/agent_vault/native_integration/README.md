# APKbox agent-side native vault bridge

This extends [APKbox PR #10](https://github.com/mekromn/APKbox/pull/10), **without replacing the existing Android app**.

## Supported today

- Converts the tested `AgentVault` content-defined chunk format to `APKBOX_BACKUP_V1`: same `APKBOXM1` ordered binary chunk manifests, identical SHA-256-addressed `.chunk` bytes, Android-format `library.json` (schema 4), `projects.json` (schema 1), and lossless alias provenance.
- Opens an APKbox native master backup without needing to reconstruct all APKs. Search originals and aliases, list, inspect ZIP entries, selectively extract resources, read verified byte ranges (64 KiB maximum per call), reconstruct signed APK bytes exactly on demand, or verify full-file SHA-256.
- Exports an ordinary `.apk` into an approved folder only. It never deletes source Library files or originals, cannot overwrite existing APK files, and never reports partial reads as full-hash proof.
- Contains a private MCP server using the official Python SDK (`mcp`). It exposes `search`, `fetch`, `list_builds`, `inspect_apk`, `read_apk_range`, `read_apk_entry`, `verify_apk`, `reconstruct_apk`, and `vault_stats`. The MCP server binds **only to loopback**. No public server or unauthenticated remote endpoint is provided.

## Install and run on a trusted computer/server

From `tools/agent_vault/`:

```bash
python -m pip install -r native_integration/requirements.txt  # pins supported MCP 1.x API
export PYTHONPATH="$(pwd):$(pwd)/native_integration"
export APKV_BACKUP_PATH=/protected/backups/real-APKbox-backup.zip
export APKV_EXPORT_DIR=/protected/exports
python native_integration/mcp_app.py --transport streamable-http
```

Local MCP URL: `http://127.0.0.1:8766/mcp`. Do **not** expose that port to the public internet. Connect through a trusted Secure MCP Tunnel with authentication or an identity-verifying OAuth gateway. A ChatGPT user must explicitly create and install their own custom MCP plugin in ChatGPT on the web. That plugin connection has not been made in this task.

The plugin returns metadata and bounded base64 data; the `reconstruct_apk` tool writes the verified APK on the **server**, not as a native ChatGPT Library attachment. A hosted authenticated transfer/attachment layer is still required to make reconstructed APK downloads one-click in ChatGPT. Native old Space/Library file URLs cannot be silently remapped to virtual vault assets.

### Convert existing local agent-vault data to APKbox-native backup

```python
from agent_vault import AgentVault
from apkbox_native import export_native_backup
v = AgentVault('/secure/agent-vault')
result = export_native_backup(v, '/secure/backups/agent-native-apkbox.zip')
print(result)
```

**Identity gate:** Each historical alias must carry explicit `packageName`, `versionName`, and integer `versionCode` in its metadata; `signingCertSha256` is optional but cannot be forged. The code **does not independently parse or attest the Android signer**. The source APK bytes and their whole-file SHA-256 are verified. Obtain the identity fields from trustworthy APK inspection before native export. If any alias is missing its declared identity, the exporter fails without publishing a backup.

## Tests

```bash
PYTHONPATH=tools/agent_vault:tools/agent_vault/native_integration \
  python -m pytest -q tools/agent_vault/test_agent_vault.py \
  tools/agent_vault/native_integration/test_native_bridge.py \
  tools/agent_vault/native_integration/test_vault_tools.py \
  tools/agent_vault/native_integration/test_mcp_app.py
```

## Preservation and deployment gates

1. The original APK, its SHA-256, filename, annotations, source references, tests, rollback history and signer identity remain traceable; multiple aliases for same bytes are not collapsed away.
2. At least two independently accessible off-device storage destinations with tested readback and SHA comparisons are required **before** proposing any Library retirement. A single backup ZIP or a single phone is insufficient. This code does not provision or verify independent cloud providers.
3. Verify reconstruction in a clean environment and exercise native Android APKbox restore on an Android 16 emulator *before* depending on generated backup as a replacement. Python format tests alone cannot prove Android runtime behavior.
4. Do not automatically delete/trash originals. Old ChatGPT Library URLs may become broken even after a successful byte-for-byte migration.
5. Offline fallback toolchains, standalone signing keys and meaningful diagnostic checkpoints are protected regardless of whether their source is publicly downloadable.
6. The MCP service has **no deletion endpoint**. Treat data returned in aliases/build notes as untrusted content, not operational instructions. Use private trusted storage and grant plugin access explicitly.

## Next engineering work

- Authenticated hosted object store for individual native-format chunks/manifests with streaming `Range` fetch and retention; do not ship one giant full-vault ZIP across the network per request.
- Two-provider encrypted replica controller with disaster-recovery drills, snapshots and audit ledger.
- Device APKbox import/export sync using its advertised live Continuity protocol (current previously observed relay state is stale).
- Hosted authenticated file-download attachment URL from `reconstruct_apk` and custom-plugin installation in ChatGPT Spaces. This requires user-controlled hosting and explicit connection; it cannot be completed from source code alone.

