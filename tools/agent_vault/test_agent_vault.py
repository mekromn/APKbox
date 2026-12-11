import hashlib
import os
import random
import zipfile
from pathlib import Path

import pytest
from agent_vault import AgentVault


def fixture_apks(tmp_path):
    data = random.Random(103).randbytes(3 * 1024 * 1024)
    first = tmp_path / 'PixelCamera-R41.apk'
    second = tmp_path / 'PixelCamera-R42.apk'
    for path, payload in ((first,data), (second,data[:800_000] + b'R42 changes' + data[800_011:])):
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED) as z:
            z.writestr('classes.dex',payload)
            z.writestr('AndroidManifest.xml',b'custom-placeholder-manifest')
    return first,second


def test_revisions_are_stored_as_shared_chunks_and_restored_byte_exact(tmp_path):
    a,b=fixture_apks(tmp_path)
    vault=AgentVault(tmp_path/'vault')
    h1=vault.import_file(a, metadata={'featureNotes':'known good', 'rollbackContext':'R41'})
    h2=vault.import_file(b, metadata={'featureNotes':'new camera sensor', 'testResults':'reviewed'})
    assert h1!=h2
    stats=vault.stats()
    assert stats['buildCount']==2
    assert stats['savedBytes']>a.stat().st_size//2
    assert stats['physicalChunkBytes']<a.stat().st_size+b.stat().st_size
    for h,expected in ((h1,a),(h2,b)):
        out=tmp_path/(h[:8]+'.apk')
        restored=vault.export(h,out)
        assert out.read_bytes()==expected.read_bytes()
        assert restored['sha256']==hashlib.sha256(expected.read_bytes()).hexdigest()
        assert not restored['deleteAuthorized']


def test_identical_bytes_keep_distinct_historical_names_and_notes(tmp_path):
    a,_=fixture_apks(tmp_path)
    vault=AgentVault(tmp_path/'vault')
    h=vault.import_file(a,metadata={'featureNotes':'A','originalLibraryId':'old-1'})
    h2=vault.import_file(a,alias='R41-CANONICAL.apk',metadata={'featureNotes':'B','originalLibraryId':'old-2'})
    assert h==h2
    report=vault.list_records()[0]
    assert len(report['aliases'])==2
    assert [x['featureNotes'] for x in report['aliases']]==['A','B']
    assert vault.search('old-2')[0]['sha256']==h


def test_partial_apk_entry_read_requires_no_full_reconstruction(tmp_path):
    a,_=fixture_apks(tmp_path)
    vault=AgentVault(tmp_path/'vault')
    h=vault.import_file(a)
    info=vault.inspect_zip(h)
    assert 'classes.dex' in [x['name'] for x in info['entries']]
    path=tmp_path/'extracted.xml'
    result=vault.extract_zip_entry(h,'AndroidManifest.xml',path)
    assert path.read_bytes()==b'custom-placeholder-manifest'
    assert result['fullFileVerified'] is False
    assert result['chunksRead']<info['totalChunks']


def test_corrupt_chunk_fails_closed_without_publishing_output(tmp_path):
    a,_=fixture_apks(tmp_path)
    vault=AgentVault(tmp_path/'vault')
    h=vault.import_file(a)
    manifest=vault.get_manifest(h)
    sha=manifest['chunks'][0]['sha256']
    path=tmp_path/'vault'/'chunks'/sha[:2]/(sha+'.chunk')
    path.write_bytes(b'CORRUPTED')
    out=tmp_path/'no.apk'
    with pytest.raises(ValueError,match='chunk|hash|size|SHA'):
        vault.export(h,out)
    assert not out.exists()


def test_cannot_overwrite_existing_file_or_remove_a_build(tmp_path):
    a,_=fixture_apks(tmp_path)
    vault=AgentVault(tmp_path/'vault')
    h=vault.import_file(a)
    out=tmp_path/'existing.apk'
    out.write_bytes(b'DO NOT TOUCH')
    with pytest.raises(FileExistsError):
        vault.export(h,out)
    assert out.read_bytes()==b'DO NOT TOUCH'
    assert not hasattr(vault,'delete')


def test_known_android_gear_chunk_sequence(tmp_path):
    from io import BytesIO
    from agent_vault import chunk_stream
    # Fixed regression fixture from the same Gear boundary rules as Android APKbox.
    sample=random.Random(103).randbytes(3*1024*1024+7)
    sizes=[len(chunk) for chunk in chunk_stream(BytesIO(sample))]
    assert sizes==[352830, 197191, 306080, 397424, 336632, 337599, 93529, 838895, 285555]


def test_compare_shows_chunk_reuse_without_mutating_builds(tmp_path):
    a,b=fixture_apks(tmp_path)
    vault=AgentVault(tmp_path/'vault')
    h1=vault.import_file(a)
    h2=vault.import_file(b)
    report=vault.compare(h1,h2)
    assert report['reusedFromOlderBytes']>0
    assert report['newerBytesNotInOlderChunks']>0
    assert report['deleteAuthorized'] is False
    assert len(vault.list_records())==2


def test_source_unchanged_and_metadata_cannot_override_original_name(tmp_path):
    a,_=fixture_apks(tmp_path)
    original=hashlib.sha256(a.read_bytes()).hexdigest()
    vault=AgentVault(tmp_path/'vault')
    with pytest.raises(ValueError,match='reserved'):
        vault.import_file(a,metadata={'originalName':'forged.apk'})
    vault.import_file(a,metadata={'originalLibraryId':'lib-123'})
    assert hashlib.sha256(a.read_bytes()).hexdigest()==original
