import hashlib
import io
import json
import os
import struct
import sys
import zipfile
from pathlib import Path

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_vault import AgentVault
from apkbox_native import ApkboxNativeBackup, export_native_backup


def make_revisions(tmp_path):
    a = tmp_path/'R41.apk'
    b = tmp_path/'R42.apk'
    original = b'A' * 600000 + b'B' * 600000 + b'C' * 600000
    for path, body in ((a, original), (b, original[:300000] + b'R42' + original[300003:])):
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('classes.dex',body)
            z.writestr('AndroidManifest.xml',b'original binary AXML placeholder')
    vault = AgentVault(tmp_path/'agent')
    metadata = {'packageName':'com.example.camera', 'projectName':'Camera', 'versionName':'41',
                'versionCode':41, 'signingCertSha256':'f'*64, 'libraryFileId':'source41',
                'featureNotes':'R41 known-good', 'rollbackContext':'Works offline', 'testResults':'launch pass'}
    h1 = vault.import_file(a,metadata=metadata)
    h1_duplicate = vault.import_file(a,alias='R41-recover.apk',metadata={**metadata,'libraryFileId':'source41-backup','featureNotes':'Recovery fallback'})
    assert h1==h1_duplicate
    h2 = vault.import_file(b,metadata={**metadata,'versionName':'42','versionCode':42,
                                      'libraryFileId':'source42','featureNotes':'R42 matrix update'})
    return a,b,vault,h1,h2


def test_backup_exactly_matches_android_apkbox_manifest_format(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    archive=tmp_path/'native.zip'
    report=export_native_backup(vault,archive)
    assert report['records']==2
    assert report['fullFileVerified'] and report['deleteAuthorized'] is False
    with zipfile.ZipFile(archive) as z:
        assert json.loads(z.read('backup.json'))['format']=='APKBOX_BACKUP_V1'
        idx=json.loads(z.read('vault/library.json'))
        assert idx['schema']==4
        assert len(idx['records'])==2
        assert json.loads(z.read('vault/projects.json'))['projects'][0]['packageName']=='com.example.camera'
        for record in idx['records']:
            raw=z.read('vault/manifests/'+record['id']+'.apkm')
            assert raw[:8]==b'APKBOXM1'
            n=struct.unpack_from('>i',raw,8)[0]
            assert len(raw)==12+n*36
            assert record['chunkCount']==n
            payload=bytearray()
            for i in range(n):
                at=12+i*36
                sha=raw[at:at+32].hex()
                length=struct.unpack_from('>i',raw,at+32)[0]
                chunk=z.read(f'vault/chunks/{sha[:2]}/{sha}.chunk')
                assert hashlib.sha256(chunk).hexdigest()==sha
                assert len(chunk)==length
                payload.extend(chunk)
            assert len(payload)==record['sizeBytes']
            assert hashlib.sha256(payload).hexdigest()==record['sha256']
        assert z.namelist().count('vault/chunks/'+h1[:2]+'/'+h1+'.chunk')==0


def test_independent_reader_recovers_original_signed_bytes(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    archive=tmp_path/'native.zip'
    export_native_backup(vault,archive)
    reader=ApkboxNativeBackup(archive)
    assert len(reader.list_records())==2
    assert len(reader.search('R42 matrix update'))==1
    for sha, original in ((h1,a),(h2,b)):
        recovered=tmp_path/(sha[:12]+'.apk')
        result=reader.export_exact(sha,recovered)
        assert result['fullFileVerified']
        assert recovered.read_bytes()==original.read_bytes()
    assert reader.inspect_zip(h2)['fullFileVerified'] is False
    result=reader.extract_entry(h2,'AndroidManifest.xml',tmp_path/'manifest.bin')
    assert result['fullFileVerified'] is False
    assert (tmp_path/'manifest.bin').read_bytes()==b'original binary AXML placeholder'


def test_all_historical_labels_survive_single_native_record(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    archive=tmp_path/'native.zip'; export_native_backup(vault,archive)
    with zipfile.ZipFile(archive) as z:
        x=json.loads(z.read(f'vault/provenance/{h1}.json'))
    assert len(x)==2
    assert {v['originalName'] for v in x}=={'R41.apk','R41-recover.apk'}
    assert {v['libraryFileId'] for v in x}=={'source41','source41-backup'}
    assert all(v['rollbackContext']=='Works offline' for v in x)


def test_identity_required_and_no_original_files_deleted(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    before=[hashlib.sha256(p.read_bytes()).hexdigest() for p in [a,b]]
    vault.import_file(a,alias='unidentified',metadata={'featureNotes':'unknown package'})
    with pytest.raises(ValueError,match='identity|packageName'):
        export_native_backup(vault,tmp_path/'invalid.zip')
    assert not (tmp_path/'invalid.zip').exists()
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in [a,b]]==before


def test_corruption_refuses_to_publish_backup_or_apk(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    c=vault.get_manifest(h2)['chunks'][0]
    p=tmp_path/'agent'/'chunks'/c['sha256'][:2]/(c['sha256']+'.chunk')
    p.write_bytes(b'broken')
    with pytest.raises(ValueError,match='chunk|SHA'):
        export_native_backup(vault,tmp_path/'bad.zip')
    assert not (tmp_path/'bad.zip').exists()


def test_no_overwrite_or_alias_reinterpretation(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    dest=tmp_path/'existing.zip'
    dest.write_bytes(b'LEAVE ALONE')
    with pytest.raises(FileExistsError):export_native_backup(vault,dest)
    assert dest.read_bytes()==b'LEAVE ALONE'


def test_device_zip_is_also_readable_without_full_materialization(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    path=tmp_path/'apkbox.zip';export_native_backup(vault,path)
    reader=ApkboxNativeBackup(path)
    assert reader.verify(h1)['sha256']==h1
    info=reader.inspect_zip(h1)
    assert info['chunksRead']<info['chunksTotal']

