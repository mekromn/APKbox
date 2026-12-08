"""Tests for truly random-access APKbox backup inspection/extraction.

Constructs a real ZIP-format APK with a large payload between the desired
entry and the central directory, then wraps it in the APKbox chunk format.
"""
import hashlib
import io
import json
import os
import struct
import zipfile

import pytest
from apkbox_vault_partial import inspect_apk_entries, extract_apk_entry


def fixture_backup(tmp_path, corrupt=False):
    apk_file = io.BytesIO()
    manifest_content = b'<manifest package="com.example"/>'
    with zipfile.ZipFile(apk_file, 'w') as inner:
        inner.writestr('AndroidManifest.xml', manifest_content, compress_type=zipfile.ZIP_STORED)
        inner.writestr('assets/large-padding.bin', b'\x01\x02\x03\x04' * 1024 * 1024, compress_type=zipfile.ZIP_STORED)
        inner.writestr('lib/arm64-v8a/libexample.so', b'ELF-example', compress_type=zipfile.ZIP_STORED)
    payload = apk_file.getvalue()
    chunks = [payload[i:i+131072] for i in range(0, len(payload), 131072)]
    sha = hashlib.sha256(payload).hexdigest()
    backup = tmp_path / 'vault.zip'
    with zipfile.ZipFile(backup, 'w') as outer:
        outer.writestr('backup.json', json.dumps({'format': 'APKBOX_BACKUP_V1'}))
        outer.writestr('vault/library.json', json.dumps({'records': [
            {'id': 'record-1', 'sha256': sha, 'sizeBytes': len(payload), 'packageName': 'com.example'}
        ]}))
        manifest = b'APKBOXM1' + struct.pack('>i', len(chunks))
        written = set()
        for index, chunk in enumerate(chunks):
            digest = hashlib.sha256(chunk).hexdigest()
            manifest += bytes.fromhex(digest) + struct.pack('>i', len(chunk))
            if digest not in written:
                data = bytes([chunk[0]^1])+chunk[1:] if corrupt and index==0 else chunk
                outer.writestr(f'vault/chunks/{digest[:2]}/{digest}.chunk', data)
                written.add(digest)
        outer.writestr('vault/manifests/record-1.apkm', manifest)
    return backup, manifest_content, len(chunks)


def test_lists_entries_without_reconstructing_whole_apk(tmp_path):
    backup, _, total = fixture_backup(tmp_path)
    report = inspect_apk_entries(backup, 'record-1')
    assert any(e['name']=='AndroidManifest.xml' for e in report['entries'])
    assert report['chunksRead'] < total
    assert report['fullApkVerified'] is False


def test_extracts_one_entry_without_reconstructing_whole_apk(tmp_path):
    backup, wanted, total = fixture_backup(tmp_path)
    out = tmp_path / 'extracted-manifest.xml'
    result = extract_apk_entry(backup, 'record-1', 'AndroidManifest.xml', out)
    assert out.read_bytes() == wanted
    assert result['chunksRead'] < total
    assert result['fullApkVerified'] is False


def test_corrupt_touched_chunk_refuses_partial_extraction(tmp_path):
    backup, _, _ = fixture_backup(tmp_path, corrupt=True)
    out = tmp_path / 'extracted.xml'
    with pytest.raises(ValueError, match='SHA-256'):
        extract_apk_entry(backup, 'record-1', 'AndroidManifest.xml', out)
    assert not out.exists()


def test_missing_entry_and_output_overwrite_fail_closed(tmp_path):
    backup, _, _ = fixture_backup(tmp_path)
    out = tmp_path / 'existing.xml'
    out.write_bytes(b'KEEP')
    with pytest.raises(FileExistsError):
        extract_apk_entry(backup, 'record-1', 'AndroidManifest.xml', out)
    with pytest.raises(KeyError):
        extract_apk_entry(backup, 'record-1', 'does-not-exist', tmp_path/'missing.xml')
    assert out.read_bytes() == b'KEEP'
