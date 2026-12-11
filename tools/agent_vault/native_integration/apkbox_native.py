"""On-demand APKbox-native backup bridge for the agent-side content-defined vault.

The archive is readable by Android APKbox VaultBackupManager (APKBOX_BACKUP_V1)
and by this independent read-only Python adapter. Sources are NEVER deleted.
No original Library URLs are replaced. No device state is modified.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import struct
import tempfile
import uuid
import zipfile
from pathlib import Path

from agent_vault import AgentVault, ChunkReader, SHA_RE, MAX_CHUNK, MAX_FILE

RECORD_RE = re.compile(r'^[A-Za-z0-9._-]{1,128}$')
MAGIC = b'APKBOXM1'
PROJECT_NAMESPACE = uuid.UUID('f1a7e917-480e-4d04-83e9-0657fcfe819a')


def _j(data):
    return json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')


def _required_identity(alias):
    for field in ('packageName','versionName','versionCode'):
        if field not in alias:
            raise ValueError(f'Missing required Android package identity: {field}')
    package = alias['packageName']
    if not isinstance(package,str) or not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+',package):
        raise ValueError('Invalid Android packageName identity')
    if not isinstance(alias['versionName'],str):
        raise ValueError('Invalid versionName identity')
    if not isinstance(alias['versionCode'],int) or isinstance(alias['versionCode'],bool) or alias['versionCode']<0:
        raise ValueError('Invalid versionCode identity')
    cert=alias.get('signingCertSha256')
    if cert is not None and (not isinstance(cert,str) or not SHA_RE.fullmatch(cert.lower())):
        raise ValueError('Invalid signingCertSha256 identity')


def export_native_backup(vault: AgentVault, output):
    """Create a verifiable APKBOX_BACKUP_V1 ZIP, without changing originals.

    Identity fields are required, never inferred from filenames. Caller must have
    obtained real signer/manifest identity from trusted APK analysis separately.
    """
    dest=Path(output)
    if dest.exists():raise FileExistsError(dest)
    if not dest.parent.is_dir():raise FileNotFoundError(dest.parent)
    idx=vault.list_records()
    records=[]; projects={}; provenance={}; manifests={}; used=set(); logical=0
    for item in idx:
        sha=item['sha256']
        if not SHA_RE.fullmatch(sha):raise ValueError('Invalid source APK SHA-256')
        whole=vault.verify(sha)
        manifest=vault.get_manifest(sha)
        if whole['sizeBytes']!=item['sizeBytes'] or not manifest['chunks']:
            raise ValueError('Missing or inconsistent APK manifest identity')
        aliases=item.get('aliases',[])
        if not aliases:raise ValueError('Missing historical build aliases')
        for alias in aliases:_required_identity(alias)
        identity=aliases[0]
        # One binary has one signed package/version identity, regardless of filename.
        for alias in aliases[1:]:
            if any(alias[field]!=identity[field] for field in ('packageName','versionName','versionCode','signingCertSha256') if field in alias and field in identity):
                raise ValueError('Conflicting package identity for identical APK bytes')
        package=identity['packageName']
        project_id=str(uuid.uuid5(PROJECT_NAMESPACE,package))
        record_id=str(uuid.uuid5(PROJECT_NAMESPACE,sha))
        added=min(a.get('importedAtEpochMs',0) for a in aliases)
        project=projects.setdefault(project_id,{'id':project_id,'name':identity.get('projectName',package),
            'packageName':package,'createdAtEpochMs':added})
        first=package not in used
        used.add(package)
        refs=manifest['chunks']
        raw=bytearray(MAGIC+struct.pack('>i',len(refs)))
        for ch in refs:
            size=ch['size'];h=ch['sha256']
            if not SHA_RE.fullmatch(h) or not isinstance(size,int) or not 0<size<=MAX_CHUNK:
                raise ValueError('Invalid content-defined chunk')
            raw.extend(bytes.fromhex(h)+struct.pack('>i',size))
        manifests[record_id]=bytes(raw)
        aliases_with_id=[{'apkRecordId':record_id,'apkSha256':sha,**a} for a in aliases]
        provenance[sha]=aliases_with_id
        rec={
            'id':record_id,'projectId':project_id,'displayName':identity['originalName'],
            'label':identity.get('label',identity['originalName']),
            'packageName':package,'versionName':identity['versionName'],
            'versionCode':identity['versionCode'],'sizeBytes':manifest['sizeBytes'],
            'sha256':sha,'signingCertSha256':identity.get('signingCertSha256'),
            'addedAtEpochMs':added,'isBase':first,'chunkCount':len(refs),
            'newBytesAdded':0,'starred':False,'title':identity.get('title',''),
            'description':identity.get('featureNotes',''),
            'notes':identity.get('testResults',''),'iconUpdatedAtEpochMs':0,
        }
        records.append(rec);logical+=manifest['sizeBytes']
    # Stable ordering makes backup diff tools predictable.
    records.sort(key=lambda r:(r['packageName'],r['addedAtEpochMs'],r['sha256']))
    first_by_package=set()
    for rec in records:
        rec['isBase']=rec['packageName'] not in first_by_package
        first_by_package.add(rec['packageName'])
    fd,temp=tempfile.mkstemp(prefix='.apkbox-backup-',suffix='.part',dir=dest.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_STORED,allowZip64=True) as z:
            z.writestr('backup.json',_j({'format':'APKBOX_BACKUP_V1','createdAtEpochMs':max((r['addedAtEpochMs'] for r in records),default=0)}))
            z.writestr('vault/library.json',_j({'schema':4,'records':records}))
            z.writestr('vault/projects.json',_j({'schema':1,'projects':sorted(projects.values(),key=lambda p:p['id'])}))
            for record_id,binary in sorted(manifests.items()):
                z.writestr(f'vault/manifests/{record_id}.apkm',binary)
            for sha,history in sorted(provenance.items()):
                z.writestr(f'vault/provenance/{sha}.json',_j(history))
            seen=set()
            for item in idx:
                for part in vault.get_manifest(item['sha256'])['chunks']:
                    hash_=part['sha256']
                    if hash_ in seen:continue
                    seen.add(hash_)
                    z.writestr(f'vault/chunks/{hash_[:2]}/{hash_}.chunk',vault._load_chunk(part))
        # Confirm this is readable independently before publishing.
        reader=ApkboxNativeBackup(temp)
        for r in records:
            reader.verify(r['sha256'])
        os.link(temp,dest)
    finally:
        Path(temp).unlink(missing_ok=True)
    return {'backupPath':str(dest),'records':len(records),'logicalBytes':logical,
            'backupBytes':dest.stat().st_size,'fullFileVerified':True,
            'deleteAuthorized':False,'sourceFileDeletionSupported':False}


class _ZipChunkSource:
    def __init__(self,z):self.z=z
    def _load_chunk(self,part):
        h=part['sha256'];size=part['size']
        if not SHA_RE.fullmatch(h) or not 0<size<=MAX_CHUNK:raise ValueError('Invalid chunk reference')
        path=f'vault/chunks/{h[:2]}/{h}.chunk'
        info=self.z.getinfo(path)
        if info.file_size!=size:raise ValueError('Chunk size mismatch')
        data=self.z.read(info)
        if hashlib.sha256(data).hexdigest()!=h or len(data)!=size:
            raise ValueError('Chunk SHA-256 mismatch')
        return data


class ApkboxNativeBackup:
    """Read existing Android APKbox backups without reconstructing whole APKs."""
    def __init__(self,path):self.path=Path(path)
    def _open(self):
        z=zipfile.ZipFile(self.path,'r')
        if len(z.namelist())!=len(set(z.namelist())):
            z.close();raise ValueError('Duplicate ZIP members')
        marker=json.loads(z.read('backup.json'))
        if marker.get('format')!='APKBOX_BACKUP_V1':z.close();raise ValueError('Wrong native backup format')
        return z
    def list_records(self):
        with self._open() as z:
            out=json.loads(z.read('vault/library.json'))
            if out.get('schema') not in (1,2,3,4) or not isinstance(out.get('records'),list):
                raise ValueError('Damaged APKbox index')
            records=out['records']
            for r in records:
                if not RECORD_RE.fullmatch(r['id']) or not SHA_RE.fullmatch(r['sha256']):
                    raise ValueError('Invalid APKbox record identity')
                member=f"vault/provenance/{r['sha256']}.json"
                if member in z.namelist():
                    r['historicalAliases']=json.loads(z.read(member))
            return records
    def search(self,query):
        q=query.strip().casefold()
        if not q:raise ValueError('Query required')
        return [r for r in self.list_records() if q in json.dumps(r,ensure_ascii=False).casefold()]
    def _find(self,sha):
        matches=[r for r in self.list_records() if r['sha256']==sha]
        if len(matches)!=1:raise KeyError('APK not found or ambiguous: '+sha)
        return matches[0]
    def _parts(self,z,r):
        raw=z.read(f"vault/manifests/{r['id']}.apkm")
        if raw[:8]!=MAGIC or len(raw)<12:raise ValueError('Invalid APKbox manifest')
        n=struct.unpack_from('>i',raw,8)[0]
        if n<1 or n>1_000_000 or len(raw)!=12+36*n:raise ValueError('Invalid APKbox manifest count')
        parts=[]
        for i in range(n):
            off=12+36*i
            hash_=raw[off:off+32].hex(); size=struct.unpack_from('>i',raw,off+32)[0]
            if not 0<size<=MAX_CHUNK:raise ValueError('Invalid chunk size')
            parts.append({'sha256':hash_,'size':size})
        if sum(p['size'] for p in parts)!=r['sizeBytes'] or r['sizeBytes']>MAX_FILE:
            raise ValueError('Original APK size differs from manifest')
        return parts
    def verify(self,sha):
        r=self._find(sha)
        with self._open() as z:
            src=_ZipChunkSource(z)
            digest=hashlib.sha256();size=0
            for p in self._parts(z,r):
                block=src._load_chunk(p);digest.update(block);size+=len(block)
            if digest.hexdigest()!=sha or size!=r['sizeBytes']:
                raise ValueError('Reconstruction SHA-256/size mismatch')
        return {'sha256':sha,'sizeBytes':size,'fullFileVerified':True,'deleteAuthorized':False}
    def export_exact(self,sha,dest):
        target=Path(dest)
        if target.exists():raise FileExistsError(target)
        if not target.parent.is_dir():raise FileNotFoundError(target.parent)
        r=self._find(sha)
        fd,temp=tempfile.mkstemp(prefix='.apkbox-native-export-',dir=target.parent)
        try:
            digest=hashlib.sha256();size=0
            with self._open() as z,os.fdopen(fd,'wb') as out:
                source=_ZipChunkSource(z)
                for part in self._parts(z,r):
                    block=source._load_chunk(part)
                    out.write(block);digest.update(block);size+=len(block)
                out.flush();os.fsync(out.fileno())
            if digest.hexdigest()!=sha or size!=r['sizeBytes']:
                raise ValueError('Export original SHA-256 mismatch')
            os.link(temp,target)
        finally:Path(temp).unlink(missing_ok=True)
        return {'sha256':sha,'bytesExported':size,'fullFileVerified':True,'deleteAuthorized':False}
    def inspect_zip(self,sha):
        r=self._find(sha)
        with self._open() as z:
            parts=self._parts(z,r)
            reader=ChunkReader(_ZipChunkSource(z),parts)
            with zipfile.ZipFile(reader,'r') as apk:
                entries=[{'name':e.filename,'bytes':e.file_size,'compressedBytes':e.compress_size} for e in apk.infolist()]
            return {'sha256':sha,'entries':entries,'chunksRead':len(reader.touched),
                    'chunksTotal':len(parts),'fullFileVerified':False,'deleteAuthorized':False}
    def extract_entry(self,sha,entry,dest):
        target=Path(dest)
        if target.exists():raise FileExistsError(target)
        if not target.parent.is_dir():raise FileNotFoundError(target.parent)
        r=self._find(sha)
        with self._open() as z:
            parts=self._parts(z,r)
            reader=ChunkReader(_ZipChunkSource(z),parts)
            with zipfile.ZipFile(reader,'r') as apk:
                info=apk.getinfo(entry)
                if info.is_dir() or info.file_size>1024**3:raise ValueError('Entry too large/invalid')
                fd,temp=tempfile.mkstemp(prefix='.apkbox-entry-',dir=target.parent)
                try:
                    size=0
                    with os.fdopen(fd,'wb') as out,apk.open(info) as src:
                        while True:
                            block=src.read(256*1024)
                            if not block:break
                            size+=len(block)
                            if size>1024**3:raise ValueError('Entry exceeds safety limit')
                            out.write(block)
                        out.flush();os.fsync(out.fileno())
                    if size!=info.file_size:raise ValueError('Entry size mismatch')
                    os.link(temp,target)
                finally:Path(temp).unlink(missing_ok=True)
        return {'sha256':sha,'entry':entry,'chunksRead':len(reader.touched),
                'chunksTotal':len(parts),'fullFileVerified':False,
                'zipCrcVerified':True,'deleteAuthorized':False}

