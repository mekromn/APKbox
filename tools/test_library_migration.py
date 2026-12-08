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
