# Agent APK Vault — prototype

A read-only-by-default, agent-side virtual APK archive built for **exact-byte recovery**, not deletion. It stores each new APK as ordered content-defined chunks (64 KiB minimum / 256 KiB target / 1 MiB maximum) in a shared SHA-256 store. Identical content in later builds is referenced rather than stored again. The chunk boundary algorithm mirrors the Android APKbox Gear algorithm, but this prototype's manifest/index format is **not directly interchangeable** with the Android app.

## What already works

- Import APKs and preserve every historical alias/metadata record, even when binary bytes are identical.
- Search file names, build labels and developer-provided history.
- Compare chunks reused across versions.
- Export an ordinary original signed APK **byte-for-byte**, verifying whole-file SHA-256 and size. No overwriting existing outputs.
- Inspect an APK's ZIP member directory or extract a single member from verified shared chunks **without materializing the entire APK**. Only touched chunks get hashed, so partial inspection is never reported as full-file verification.
- Detect corrupt/missing referenced chunks and refuse to publish a partial export.
- No delete, garbage collection, or Library cleanup capability.

## Use

```sh
python agent_vault.py --vault /private/agent-apk-vault import /work/Photonix-R41.apk \
  --metadata-json '{"buildLabel":"R41","originalLibraryId":"...","featureNotes":"known-good","rollbackContext":"..."}'
python agent_vault.py --vault /private/agent-apk-vault import /work/Photonix-R42.apk \
  --metadata-json '{"buildLabel":"R42","testResults":"..."}'
python agent_vault.py --vault /private/agent-apk-vault search R41
python agent_vault.py --vault /private/agent-apk-vault stats
python agent_vault.py --vault /private/agent-apk-vault compare <SHA_R41> <SHA_R42>
python agent_vault.py --vault /private/agent-apk-vault verify <SHA_R41>
python agent_vault.py --vault /private/agent-apk-vault inspect <SHA_R41>
python agent_vault.py --vault /private/agent-apk-vault extract <SHA_R41> classes.dex /work/extracted.dex
python agent_vault.py --vault /private/agent-apk-vault export <SHA_R41> /work/Photonix-R41.apk
```

## Critical limitations

1. **Not connected to ChatGPT Space/Library.** Installing this code does not create a new ChatGPT tool or replace native Library file IDs/URLs. A hosted, authenticated connector/plugin service would be needed for ChatGPT to invoke these functions in future chats; connection requires explicit user action and supported account/workspace capabilities.
2. **Not persistent in this ChatGPT sandbox.** Put the vault on a durable independent storage destination and create at least two separately tested off-device replicas. Otherwise this prototype must never replace an original file.
3. **Not a production deletion gate.** No old ChatGPT Library items have been removed. Existing Library URLs would still break if their objects were removed; creating a recovered APK is not a transparent replacement of those URLs.
4. **Chunk sharing, not xdelta.** This saves byte-identical shared chunks, which is robust to insertions but does not capture all small byte-level differences in recompressed/encrypted content. A future optional bsdiff/xdelta backend could reduce unique chunk bytes further, but require bounded dependency depth, self-contained checkpoints, and verified export.
5. **Prototype scope.** Linux/macOS `fcntl` advisory locking and `os.link` atomic no-overwrite publication are used. Production needs platform adapters, durable audit journaling, two-phase import/backup checkpoints, retention policies, permission checks, signing identity parsing, network authentication and realistic fault injection.

## Test

```sh
python -m pytest -q test_agent_vault.py
```

All eight tests use synthetic APKs and cover exact recovery, matching aliases, partial access, corrupt chunks, overwrite prevention, deterministic content-defined chunk layout and source immutability.
