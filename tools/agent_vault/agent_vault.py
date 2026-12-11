#!/usr/bin/env python3
"""Agent-side virtual APK vault prototype: shared chunks, lossless export, ZIP inspection.

Does not delete originals or expose a network service. The vault directory must
be replicated to independent storage before it can replace any existing archive.
This is NOT a ChatGPT/Space file-provider integration; those need a connected app.
"""
from __future__ import annotations

import argparse
import bisect
import contextlib
import copy
import fcntl
import hashlib
import io
import json
import os
import re
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

MIN_CHUNK=64*1024
TARGET_CHUNK=256*1024
MAX_CHUNK=1024*1024
MAX_FILE=8*1024**3
UINT64=(1<<64)-1
SHA_RE=re.compile(r'^[0-9a-f]{64}$')


def _gear_table():
    x=0x1234ABCD5678EF01
    table=[]
    for _ in range(256):
        x^=(x<<13)&UINT64
        x^=x>>7
        x^=(x<<17)&UINT64
        x&=UINT64
        table.append(x)
    return table
GEAR=_gear_table()


def digest(path:Path):
    h=hashlib.sha256()
    size=0
    with path.open('rb') as stream:
        for buf in iter(lambda:stream.read(1024**2),b''):
            h.update(buf)
            size+=len(buf)
    return {'sha256':h.hexdigest(),'sizeBytes':size}


def _safe_atomic_json(path:Path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.parent/f'.{path.name}.{uuid.uuid4().hex}.tmp'
    try:
        with tmp.open('x',encoding='utf-8') as output:
            json.dump(data,output,sort_keys=True,ensure_ascii=False,indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def chunk_stream(reader):
    """Android APKbox-compatible content-defined Gear boundaries."""
    chunk=bytearray()
    rolling=0
    while True:
        buf=reader.read(1024**2)
        if not buf:
            break
        for value in buf:
            chunk.append(value)
            rolling=((rolling<<1)+GEAR[value]) & UINT64
            if len(chunk)>=MIN_CHUNK and (rolling&(TARGET_CHUNK-1))==0 or len(chunk)>=MAX_CHUNK:
                yield bytes(chunk)
                chunk.clear()
                rolling=0
    if chunk:
        yield bytes(chunk)


class ChunkReader(io.RawIOBase):
    def __init__(self,vault:'AgentVault',parts:list[dict]):
        super().__init__()
        self.vault=vault
        self.parts=parts
        self.starts=[0]
        for p in parts:
            self.starts.append(self.starts[-1]+p['size'])
        self.pos=0
        self._cache_id=None
        self._cache_data=b''
        self.touched=set()

    def readable(self):return True
    def seekable(self):return True
    def tell(self):return self.pos
    def seek(self,offset,whence=os.SEEK_SET):
        if whence==os.SEEK_SET: p=offset
        elif whence==os.SEEK_CUR:p=self.pos+offset
        elif whence==os.SEEK_END:p=self.starts[-1]+offset
        else:raise ValueError('Invalid seek origin')
        if p<0:raise ValueError('Negative seek')
        self.pos=p
        return p

    def readinto(self,buf):
        data=self.read(len(buf))
        buf[:len(data)]=data
        return len(data)

    def read(self,count=-1):
        if self.closed:raise ValueError('Reader closed')
        limit=max(0,self.starts[-1]-self.pos)
        if count is None or count<0: count=limit
        else: count=min(count,limit)
        out=bytearray()
        while count:
            i=bisect.bisect_right(self.starts,self.pos)-1
            if not 0<=i<len(self.parts):raise ValueError('Virtual offset beyond manifest')
            p=self.parts[i]
            if self._cache_id!=i:
                self._cache_data=self.vault._load_chunk(p)
                self._cache_id=i
                self.touched.add(i)
            start=self.pos-self.starts[i]
            data=self._cache_data[start:start+count]
            if not data:raise ValueError('Short virtual read')
            out.extend(data)
            self.pos+=len(data)
            count-=len(data)
        return bytes(out)


class AgentVault:
    """Fail-closed local prototype. No delete/GC operations by design."""
    def __init__(self,root):
        self.root=Path(root)
        self.manifests=self.root/'manifests'
        self.chunks=self.root/'chunks'
        self.index=self.root/'index.json'
        self.root.mkdir(parents=True,exist_ok=True)
        self.manifests.mkdir(exist_ok=True)
        self.chunks.mkdir(exist_ok=True)

    def _read_index(self):
        if not self.index.exists():return {'format':'AGENT_APK_VAULT_V1','records':[]}
        doc=json.loads(self.index.read_text(encoding='utf-8'))
        if doc.get('format')!='AGENT_APK_VAULT_V1' or not isinstance(doc.get('records'),list):
            raise ValueError('Unrecognized/corrupted vault index')
        return doc

    @contextlib.contextmanager
    def _locked(self):
        with (self.root/'.write.lock').open('a+b') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            try:yield
            finally:fcntl.flock(f,fcntl.LOCK_UN)

    def _chunk_path(self,sha):
        if not SHA_RE.fullmatch(sha):raise ValueError('Invalid chunk hash')
        return self.chunks/sha[:2]/f'{sha}.chunk'

    def _write_chunk(self,data):
        sha=hashlib.sha256(data).hexdigest()
        target=self._chunk_path(sha)
        target.parent.mkdir(exist_ok=True)
        if target.exists():
            if self._load_chunk({'sha256':sha,'size':len(data)})!=data:
                raise ValueError('Chunk hash collision or corruption')
            return sha,0
        temp=target.parent/f'.{sha}.{uuid.uuid4().hex}.tmp'
        try:
            with temp.open('xb') as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            try: os.link(temp,target)
            except FileExistsError:
                if self._load_chunk({'sha256':sha,'size':len(data)})!=data:
                    raise ValueError('Existing chunk failed verification')
                return sha,0
            return sha,len(data)
        finally:
            temp.unlink(missing_ok=True)

    def _load_chunk(self,p):
        sha=p['sha256']
        path=self._chunk_path(sha)
        if not path.is_file():raise ValueError(f'Missing content chunk {sha}')
        if path.stat().st_size!=p['size']:
            raise ValueError(f'Content chunk size mismatch {sha}')
        with path.open('rb') as stream:
            data=stream.read(MAX_CHUNK+1)
        if len(data)!=p['size'] or hashlib.sha256(data).hexdigest()!=sha:
            raise ValueError(f'Content chunk SHA-256 mismatch {sha}')
        return data

    def import_file(self,source,alias=None,metadata=None):
        source=Path(source)
        if not source.is_file():raise FileNotFoundError(source)
        if source.stat().st_size==0 or source.stat().st_size>MAX_FILE:
            raise ValueError('File outside supported size range')
        metadata=metadata or {}
        if not isinstance(metadata,dict):raise ValueError('Metadata must be an object')
        if len(json.dumps(metadata))>128*1024:raise ValueError('Metadata is too large')
        before=(source.stat().st_size,source.stat().st_mtime_ns)
        # Preserve raw alias data, with no guesswork about signing or version identities.
        alias_record={
            'originalName':str(alias or source.name),
            'importedAtEpochMs':int(time.time()*1000),
            'sourceFileSize':before[0],
        }
        if set(alias_record) & set(metadata):
            raise ValueError('Metadata cannot override reserved alias fields')
        alias_record.update(copy.deepcopy(metadata))
        with self._locked():
            idx=self._read_index()
            whole_hash=hashlib.sha256()
            parts=[]
            new_bytes=0
            with source.open('rb') as inp:
                for block in chunk_stream(inp):
                    whole_hash.update(block)
                    sha,added=self._write_chunk(block)
                    new_bytes+=added
                    parts.append({'sha256':sha,'size':len(block)})
            after=(source.stat().st_size,source.stat().st_mtime_ns)
            if after!=before:raise ValueError('Source changed during import; retain original')
            full_sha=whole_hash.hexdigest()
            if sum(p['size'] for p in parts)!=before[0]:raise ValueError('Import size mismatch')
            manifest_path=self.manifests/f'{full_sha}.json'
            record=next((r for r in idx['records'] if r['sha256']==full_sha),None)
            if record is None:
                manifest={'sha256':full_sha,'sizeBytes':before[0],'chunks':parts}
                if manifest_path.exists():
                    if json.loads(manifest_path.read_text())!=manifest:
                        raise ValueError('Existing manifest conflicts with imported bytes')
                else:
                    _safe_atomic_json(manifest_path,manifest)
                record={'sha256':full_sha,'sizeBytes':before[0],'aliases':[],
                        'manifest':manifest_path.relative_to(self.root).as_posix()}
                idx['records'].append(record)
            elif record['sizeBytes']!=before[0]:
                raise ValueError('Existing record size mismatch')
            record['aliases'].append(alias_record)
            _safe_atomic_json(self.index,idx)
            return full_sha

    def get_manifest(self,sha):
        if not SHA_RE.fullmatch(sha):raise ValueError('Invalid APK SHA')
        doc=json.loads((self.manifests/f'{sha}.json').read_text(encoding='utf-8'))
        if doc.get('sha256')!=sha or not isinstance(doc.get('chunks'),list):
            raise ValueError('Corrupt APK manifest')
        if sum(p['size'] for p in doc['chunks'])!=doc['sizeBytes'] or doc['sizeBytes']>MAX_FILE:
            raise ValueError('Manifest size mismatch')
        return doc

    def list_records(self):return copy.deepcopy(self._read_index()['records'])

    def search(self,query):
        q=str(query).casefold().strip()
        if not q:raise ValueError('Query cannot be empty')
        return [record for record in self.list_records() if q in json.dumps(record,ensure_ascii=False).casefold()]

    def compare(self,older_sha,newer_sha):
        """Exact reused/new chunk accounting; not a byte-level semantic source-code diff."""
        older=self.get_manifest(older_sha)
        newer=self.get_manifest(newer_sha)
        old_chunks={p['sha256'] for p in older['chunks']}
        reused=sum(p['size'] for p in newer['chunks'] if p['sha256'] in old_chunks)
        return {'olderSha256':older_sha,'newerSha256':newer_sha,
                'newerBytes':newer['sizeBytes'],'reusedFromOlderBytes':reused,
                'newerBytesNotInOlderChunks':newer['sizeBytes']-reused,
                'exactChunkReuse':True,'deleteAuthorized':False}

    def _open_virtual(self,sha):
        m=self.get_manifest(sha)
        return ChunkReader(self,m['chunks'])

    def verify(self,sha):
        m=self.get_manifest(sha)
        h=hashlib.sha256()
        count=0
        for part in m['chunks']:
            data=self._load_chunk(part)
            h.update(data)
            count+=len(data)
        if count!=m['sizeBytes'] or h.hexdigest()!=sha:
            raise ValueError('Full APK SHA-256/size mismatch')
        return {'sha256':sha,'sizeBytes':count,'fullFileVerified':True,'deleteAuthorized':False}

    def export(self,sha,destination):
        destination=Path(destination)
        if destination.exists():raise FileExistsError(destination)
        if not destination.parent.is_dir():raise FileNotFoundError(destination.parent)
        m=self.get_manifest(sha)
        fd,tmp=tempfile.mkstemp(prefix='.apkbox-export-',suffix='.part',dir=destination.parent)
        try:
            h=hashlib.sha256()
            size=0
            with os.fdopen(fd,'wb') as output:
                for p in m['chunks']:
                    data=self._load_chunk(p)
                    output.write(data)
                    h.update(data)
                    size+=len(data)
                output.flush()
                os.fsync(output.fileno())
            if h.hexdigest()!=sha or size!=m['sizeBytes']:
                raise ValueError('Full APK SHA-256 mismatch')
            os.link(tmp,destination) # immutable publish, will not overwrite existing destination
            return {'sha256':sha,'bytesExported':size,'fullFileVerified':True,'deleteAuthorized':False}
        finally:
            Path(tmp).unlink(missing_ok=True)

    def inspect_zip(self,sha):
        reader=self._open_virtual(sha)
        with zipfile.ZipFile(reader,'r') as package:
            entries=[{'name':item.filename,'bytes':item.file_size,'compressedBytes':item.compress_size}
                     for item in package.infolist()]
        return {'sha256':sha,'entries':entries,'chunksRead':len(reader.touched),
                'totalChunks':len(reader.parts),'fullFileVerified':False}

    def extract_zip_entry(self,sha,member,destination):
        destination=Path(destination)
        if destination.exists():raise FileExistsError(destination)
        if not destination.parent.is_dir():raise FileNotFoundError(destination.parent)
        reader=self._open_virtual(sha)
        with zipfile.ZipFile(reader,'r') as package:
            info=package.getinfo(member)
            if info.is_dir() or info.file_size>MAX_FILE:
                raise ValueError('Invalid or excessively large archive entry')
            fd,tmp=tempfile.mkstemp(prefix='.apkbox-extract-',dir=destination.parent)
            try:
                length=0
                with os.fdopen(fd,'wb') as output,package.open(info) as source:
                    while True:
                        block=source.read(262144)
                        if not block:break
                        length+=len(block)
                        if length>MAX_FILE:raise ValueError('Entry too large')
                        output.write(block)
                    output.flush()
                    os.fsync(output.fileno())
                if length!=info.file_size:raise ValueError('Entry size mismatch')
                os.link(tmp,destination)
            finally:Path(tmp).unlink(missing_ok=True)
        return {'sha256':sha,'entry':member,'bytesExtracted':length,'chunksRead':len(reader.touched),
                'totalChunks':len(reader.parts),'zipCrcVerified':True,
                'fullFileVerified':False,'deleteAuthorized':False}

    def stats(self):
        records=self.list_records()
        unique_files=list(self.chunks.glob('*/*.chunk'))
        logical=sum(r['sizeBytes'] for r in records)
        physical=sum(p.stat().st_size for p in unique_files)
        return {'buildCount':len(records),'aliasCount':sum(len(r['aliases']) for r in records),
                'logicalBytes':logical,'physicalChunkBytes':physical,
                'savedBytes':logical-physical,'chunkCount':len(unique_files),
                'sourceFileDeletionSupported':False}


def _main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vault',required=True,help='Persistent content-addressed vault directory')
    commands=parser.add_subparsers(dest='command',required=True)
    p=commands.add_parser('import')
    p.add_argument('file');p.add_argument('--alias');p.add_argument('--metadata-json')
    commands.add_parser('list')
    commands.add_parser('stats')
    p=commands.add_parser('search');p.add_argument('query')
    p=commands.add_parser('verify');p.add_argument('sha')
    p=commands.add_parser('compare');p.add_argument('older');p.add_argument('newer')
    p=commands.add_parser('export');p.add_argument('sha');p.add_argument('output')
    p=commands.add_parser('inspect');p.add_argument('sha')
    p=commands.add_parser('extract');p.add_argument('sha');p.add_argument('entry');p.add_argument('output')
    args=parser.parse_args()
    vault=AgentVault(args.vault)
    if args.command=='import':r={'sha256':vault.import_file(args.file,args.alias,json.loads(args.metadata_json) if args.metadata_json else None)}
    elif args.command=='list':r=vault.list_records()
    elif args.command=='search':r=vault.search(args.query)
    elif args.command=='stats':r=vault.stats()
    elif args.command=='verify':r=vault.verify(args.sha)
    elif args.command=='compare':r=vault.compare(args.older,args.newer)
    elif args.command=='export':r=vault.export(args.sha,args.output)
    elif args.command=='inspect':r=vault.inspect_zip(args.sha)
    else:r=vault.extract_zip_entry(args.sha,args.entry,args.output)
    print(json.dumps(r,ensure_ascii=False,indent=2))

if __name__=='__main__':_main()
