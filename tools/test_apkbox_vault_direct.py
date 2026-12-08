import hashlib
import json
import struct
import zipfile

import pytest
from apkbox_vault_direct import list_records, restore_record, search_records


def sample_backup(path, *, damage_chunk=False, missing_chunk=False, damage_sha=False, aliases=False):
    first, second = b'APK-BYTES-v1', b'\x00\xff' * 10
    content = first + second
    sha = hashlib.sha256(content).hexdigest()
    chunks = [(hashlib.sha256(part).hexdigest(), part) for part in [first, second]]
    manifest = b'APKBOXM1' + struct.pack('>i', len(chunks))
    manifest += b''.join(bytes.fromhex(h) + struct.pack('>i', len(part)) for h, part in chunks)
    record = {
        'id': 'record-1', 'displayName': 'MyAPK.apk', 'sha256': '0'*64 if damage_sha else sha,
        'sizeBytes': len(content), 'packageName': 'com.example.app', 'projectId': 'p1'
    }
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('backup.json', json.dumps({'format': 'APKBOX_BACKUP_V1'}))
        z.writestr('vault/library.json', json.dumps({'records': [record]}))
        z.writestr('vault/manifests/record-1.apkm', manifest)
        if aliases:
            z.writestr(f'vault/provenance/{sha}.json', json.dumps([{'apkRecordId': 'record-1', 'originalName': 'Camera Fixed Lens.apk', 'libraryPath': '/PixelCamera/R42.apk', 'title': 'Camera R42'}]))
        for i, (digest, part) in enumerate(chunks):
            if missing_chunk and i == 1:
                continue
            if damage_chunk and i == 1:
                part = bytes([part[0] ^ 1]) + part[1:]
            z.writestr(f'vault/chunks/{digest[:2]}/{digest}.chunk', part)
    return content, sha


def test_lists_library_records_without_extracting_apks(tmp_path):
    backup = tmp_path / 'vault.zip'
    _, sha = sample_backup(backup)
    records = list_records(backup)
    assert len(records) == 1
    assert records[0]['sha256'] == sha


def test_restores_exact_apk_from_backup_without_phone(tmp_path):
    backup = tmp_path / 'vault.zip'
    expected, sha = sample_backup(backup)
    path = tmp_path / 'restored.apk'
    result = restore_record(backup, 'record-1', path)
    assert path.read_bytes() == expected
    assert result['sha256'] == sha
    assert result['bytesVerified'] == len(expected)
    assert result['transport'] == 'direct-vault-backup'


@pytest.mark.parametrize('mode', ['damage_chunk', 'missing_chunk', 'damage_sha'])
def test_corruption_never_publishes_partial_apk(tmp_path, mode):
    backup = tmp_path / 'vault.zip'
    sample_backup(backup, **{mode: True})
    out = tmp_path / 'restored.apk'
    with pytest.raises((ValueError, KeyError)):
        restore_record(backup, 'record-1', out)
    assert not out.exists()


def test_refuses_existing_output(tmp_path):
    backup = tmp_path / 'vault.zip'
    sample_backup(backup)
    out = tmp_path / 'existing.apk'
    out.write_bytes(b'KEEP')
    with pytest.raises(FileExistsError):
        restore_record(backup, 'record-1', out)
    assert out.read_bytes() == b'KEEP'


def test_missing_record_fails_closed(tmp_path):
    backup = tmp_path / 'vault.zip'
    sample_backup(backup)
    with pytest.raises(KeyError):
        restore_record(backup, 'unknown', tmp_path/'never.apk')

def test_direct_search_finds_historical_aliases(tmp_path):
    backup = tmp_path / 'vault.zip'
    sample_backup(backup, aliases=True)
    records = list_records(backup)
    assert records[0]['provenanceAliases'][0]['originalName'] == 'Camera Fixed Lens.apk'
    assert len(search_records(backup, 'R42')) == 1
    assert len(search_records(backup, 'not-a-build')) == 0
