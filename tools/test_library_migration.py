import json
import pytest
from library_migration import receipt, save_receipt

def test_identical_independent_files_produce_non_deleting_receipt(tmp_path):
    src, rec = tmp_path/'original.apk', tmp_path/'recovered.apk'
    src.write_bytes(b'APK bytes \\x00\\xff')
    rec.write_bytes(src.read_bytes())
    r = receipt(src, rec, 'library-file-123', 'apk-record-456', 'pull-job-789')
    assert r['roundTripVerified'] is True
    assert r['deleteAuthorized'] is False
    assert r['sizeBytes'] == src.stat().st_size
    assert len(r['sha256']) == 64
    out = tmp_path/'receipt.json'
    save_receipt(out, r)
    assert json.loads(out.read_text())['libraryFileId'] == 'library-file-123'
    with pytest.raises(FileExistsError):
        save_receipt(out, r)

def test_mismatch_is_rejected(tmp_path):
    a, b = tmp_path/'a.apk', tmp_path/'b.apk'
    a.write_bytes(b'A'); b.write_bytes(b'B')
    with pytest.raises(ValueError, match='RECOVERY FAILED'):
        receipt(a, b, 'library', 'record', 'job')

def test_same_file_is_not_a_round_trip(tmp_path):
    a = tmp_path/'a.apk'; a.write_bytes(b'APK')
    with pytest.raises(ValueError, match='different file'):
        receipt(a, a, 'library', 'record', 'job')

def test_missing_evidence_is_rejected(tmp_path):
    a, b = tmp_path/'a.apk', tmp_path/'b.apk'
    a.write_bytes(b'APK'); b.write_bytes(b'APK')
    with pytest.raises(ValueError, match='retrieval_proof'):
        receipt(a, b, 'library', 'record', '')

def test_missing_file_is_rejected(tmp_path):
    a = tmp_path/'a.apk'; a.write_bytes(b'APK')
    with pytest.raises(ValueError, match='required'):
        receipt(a, tmp_path/'missing.apk', 'library', 'record', 'job')

from migration_guard import audit_replicas

def _full_provenance():
    return {
        'originalNames': ['CameraR42.apk', 'camera-r42-working.apk'],
        'libraryFileId': 'lib-A',
        'libraryPath': '/PixelCamera/CameraR42.apk',
        'buildLabels': ['R42', 'known-working', 'rollback'],
        'featureNotes': 'Preserve tint matrix and HDR restoration',
        'testResults': 'Camera startup and switching verified',
        'rollbackContext': 'Restore R41 for native JNI regressions',
        'sourceRevision': 'commit:012345',
        'sourceFiles': ['Camera-R42-source.zip'],
        'historicalVersionsVerified': True,
        'partialInspectionVerified': True,
    }

def _replicas(tmp_path, payload=b'ORIGINAL SIGNED APK'):
    result = []
    for n, provider in enumerate(('cloud-a', 'cloud-b')):
        p = tmp_path / f'backup_{n}.apk'
        p.write_bytes(payload)
        result.append({'path': str(p), 'provider': provider,
                       'account': f'account-{n}', 'backupId': f'backup-{n}',
                       'retrievalProof': f'checked-readback-{n}'})
    return result

def test_multi_provider_recovery_never_authorizes_automatic_deletion(tmp_path):
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    proof = audit_replicas(src, _replicas(tmp_path), _full_provenance())
    assert proof['twoIndependentCopiesVerified'] is True
    assert proof['portableExportsVerified'] is True
    assert proof['deleteAuthorized'] is False
    assert proof['provenance']['rollbackContext'] == _full_provenance()['rollbackContext']
    assert len(proof['replicas']) == 2

def test_single_provider_is_not_independent_recovery(tmp_path):
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    replicas = _replicas(tmp_path)
    replicas[1]['provider'] = replicas[0]['provider']
    with pytest.raises(ValueError, match='independent'):
        audit_replicas(src, replicas, _full_provenance())

def test_one_missing_or_corrupt_replica_blocks_migration(tmp_path):
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    replicas = _replicas(tmp_path)
    (tmp_path/'backup_1.apk').write_bytes(b'corruption')
    with pytest.raises(ValueError, match='SHA-256'):
        audit_replicas(src, replicas, _full_provenance())

def test_same_inode_replica_not_independent(tmp_path):
    import os
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    replicas = _replicas(tmp_path)
    (tmp_path/'backup_1.apk').unlink()
    os.link(tmp_path/'backup_0.apk', tmp_path/'backup_1.apk')
    with pytest.raises(ValueError, match='independent'):
        audit_replicas(src, replicas, _full_provenance())

def test_missing_historical_context_blocks_migration(tmp_path):
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    p = _full_provenance()
    p.pop('rollbackContext')
    with pytest.raises(ValueError, match='provenance'):
        audit_replicas(src, _replicas(tmp_path), p)

def test_missing_partial_inspection_blocks_migration(tmp_path):
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    p = _full_provenance()
    p['partialInspectionVerified'] = False
    with pytest.raises(ValueError, match='inspection'):
        audit_replicas(src, _replicas(tmp_path), p)

def test_no_automatic_deletion_even_with_approval_flag(tmp_path):
    src = tmp_path / 'original.apk'
    src.write_bytes(b'ORIGINAL SIGNED APK')
    proof = audit_replicas(src, _replicas(tmp_path), _full_provenance(), user_approved=True)
    assert proof['deleteAuthorized'] is False
    assert src.read_bytes() == b'ORIGINAL SIGNED APK'
