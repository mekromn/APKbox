# Offline reader and private MCP deployment

Source: `mekromn/APKbox/tools/agent_vault/` on the `feature/agent-vault-native-mcp` branch until merged.

## Local only: no connector required

If a genuine `APKBOX_BACKUP_V1` ZIP is already accessible in a trusted sandbox, use the Python `ApkboxNativeBackup` reader and `VaultTools` in `tools/agent_vault/native_integration/`. This reads existing backup files without changing the Android phone, ChatGPT Library or original ZIP.

```bash
export PYTHONPATH="tools/agent_vault:tools/agent_vault/native_integration"
python - <<'PY'
from vault_tools import VaultTools
client = VaultTools('/secure/backup/real-apkbox-master.zip', '/secure/verified-apk-exports')
print(client.list_builds(0,10))
print(client.search('known-good',25))
# For exact SHA identity:
# print(client.inspect('0123...64 chars'))
# print(client.verify('0123...64 chars'))
PY
```

The backup must actually exist. Do not invent backup paths or substitute filenames for verified whole-file SHA-256.

To export an original, `client.materialize(verified_full_sha)` creates `<sha>.apk` in the specified export directory; output bytes are hash-verified and existing mismatched exports are never overwritten. Such a path is **not** a ChatGPT attachment until a supported file transfer materializes the bytes into the conversation.

## MCP locally: stdio or loopback only

Install a tested **MCP Python SDK 1.x**, not 2.x, for the current `FastMCP` API, plus tests:

```bash
python -m pip install -r tools/agent_vault/native_integration/requirements.txt
export PYTHONPATH="tools/agent_vault:tools/agent_vault/native_integration"
export APKV_BACKUP_PATH=/secure/backup/real-apkbox-master.zip
export APKV_EXPORT_DIR=/secure/verified-apk-exports
python tools/agent_vault/native_integration/mcp_app.py --transport stdio
```

For a **private, loopback-only** HTTP variant use `--transport streamable-http`. Default local URL: `http://127.0.0.1:8766/mcp`. Do **not** bind publicly or set up port forwarding. The example server has no built-in OAuth/authentication. Access outside the host requires a separately audited, authenticated private gateway with per-user authorization, secret management, rate limits and transport encryption.

A user must explicitly connect/install any custom MCP plugin in ChatGPT. A code branch, skill file, or test run does **not** connect ChatGPT to this server or make any APK automatically visible in a Space.

## Live Android APKbox

For builds stored on the **device**, first look for an independently accessible up-to-date master backup. If unavailable, read `mekromn/Continuity:skills/apkbox-remote-bridge/SKILL.md`, check a **fresh** live device heartbeat and advertised command schema, and only then use the current supported `PROJECT_LIST`/`APK_SEARCH`/`APK_INSPECT`/`APK_PULL` flow.

Never send `APK_ARCHIVE_URL` to a device unless that command appears in fresh `remoteCommandTypes` and the user approves any needed mutation. The mere existence of code or a merged PR cannot establish deployment.

## True Space-like access still requires these integrations

- A durable, indexed storage backend for chunks/manifests with suitable replication, retention and authenticated selective retrieval.
- A connected MCP service reachable through the user's explicitly authorized app/connector.
- A supported way to transfer a reconstructed file from that service into a conversation attachment.
- Native Space/Library link remapping is **not** under this skill's control. Leave old Library objects active if original URLs must keep working.
- Independent Android-16 restore tests and off-device backups, not just Python mock/fixture tests.

Use `vault_stats` for dedup performance; never present unique-chunk savings as actual ChatGPT quota freed.
