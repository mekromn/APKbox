import base64
import hashlib
from pathlib import Path
import pytest

from test_native_bridge import make_revisions
from apkbox_native import export_native_backup
from vault_tools import VaultTools


def setup(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    backup=tmp_path/'remote-backup.zip'
    export_native_backup(vault,backup)
    service=VaultTools(backup, tmp_path/'exported')
    return a,b,h1,h2,service


def test_search_finds_historical_build_by_old_library_alias(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    found=svc.search('source41-backup')
    assert len(found)==1 and found[0]['sha256']==h1
    assert 'R41-recover.apk' in found[0]['historicalNames']


def test_range_read_returns_verified_original_bytes_without_full_reconstruction(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    expected=a.read_bytes()[1000:1417]
    result=svc.read_range(h1,1000,417)
    assert base64.b64decode(result['dataBase64'])==expected
    assert result['rangeSha256']==hashlib.sha256(expected).hexdigest()
    assert result['fullFileVerified'] is False
    assert result['chunksRead']<result['chunksTotal']


def test_range_is_strictly_bounded_and_source_is_immutable(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    before=hashlib.sha256(a.read_bytes()).hexdigest()
    for offset,length in [(-1,100),(0,0),(0,65537),(a.stat().st_size,1)]:
        with pytest.raises(ValueError):svc.read_range(h1,offset,length)
    assert hashlib.sha256(a.read_bytes()).hexdigest()==before


def test_materialize_exact_apk_on_demand_and_reuse_same_sha(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    first=svc.materialize(h1)
    second=svc.materialize(h1)
    assert first['filePath']==second['filePath']
    assert Path(first['filePath']).read_bytes()==a.read_bytes()
    assert first['fullFileVerified'] is True
    assert first['deleteAuthorized'] is False


def test_preexisting_corrupted_export_is_not_overwritten(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    output=tmp_path/'exported'/f'{h1}.apk'
    output.parent.mkdir(exist_ok=True)
    output.write_bytes(b'Corrupt')
    with pytest.raises(ValueError,match='existing|corrupt'):
        svc.materialize(h1)
    assert output.read_bytes()==b'Corrupt'


def test_preview_entry_is_bounded_and_original_is_unchanged(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    result=svc.preview_entry(h2,'AndroidManifest.xml',0,24)
    assert base64.b64decode(result['dataBase64'])==b'original binary AXML pla'
    assert result['fullFileVerified'] is False
    with pytest.raises(ValueError):svc.preview_entry(h2,'classes.dex',0,65537)
    assert b'original binary AXML placeholder' in b.read_bytes()


def test_cleanup_review_keeps_hash_verified_apk_without_functional_assessment(tmp_path):
    a,b,h1,h2,svc=setup(tmp_path)
    backup_before=hashlib.sha256(svc.backup.read_bytes()).hexdigest()
    assert svc.verify(h1)['fullFileVerified'] is True
    result=svc.cleanup_review({'id':'source41','revision':0,'sha256':h1,
        'sizeBytes':a.stat().st_size,'name':a.name,'originalNames':[a.name],
        'originalIds':['source41'],'aliases':[],
        'originalLinks':['https://chatgpt.com/library?file_id=source41']})
    assert result['decision']=='KEEP'
    assert result['recommendationEligible'] is False
    assert result['deleteAuthorized'] is False
    assert 'MISSING_ASSESSMENT' in result['reasons']
    assert hashlib.sha256(svc.backup.read_bytes()).hexdigest()==backup_before
    assert not list(svc.export_dir.iterdir())


def test_cleanup_review_does_not_need_to_open_or_modify_a_vault():
    result=VaultTools.cleanup_review(None,{'decision':'ELIGIBLE_FOR_REVIEW'})
    assert result['decision']=='KEEP'
    assert result['deleteAuthorized'] is False

