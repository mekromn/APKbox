"""Bounded, read-only-by-default agent tools over an APKbox native vault backup.

Never changes ChatGPT Library objects and never mutates APKbox source backup.
'export' creates a verified ordinary APK only in the configured export directory.
"""
from __future__ import annotations
import base64
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from apkbox_native import ApkboxNativeBackup, _ZipChunkSource
from agent_vault import ChunkReader, SHA_RE, digest

# The native MCP service can also run as a standalone script from this directory.
# Add this checkout's tools directory for the shared policy implementation.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dependency_review import review_candidate

MAX_TOOL_BYTES = 65536

class VaultTools:
    def __init__(self, backup, export_dir):
        self.backup=Path(backup)
        self.reader=ApkboxNativeBackup(self.backup)
        self.export_dir=Path(export_dir)
        self.export_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def cleanup_review(candidate, assessment=None):
        """Assess supplied dependency evidence; never authorize or perform Trash."""
        return review_candidate(candidate, assessment)

    @staticmethod
    def _brief(rec):
        aliases=rec.get('historicalAliases',[])
        return {'sha256':rec['sha256'], 'apkRecordId':rec['id'],
                'packageName':rec['packageName'],'versionName':rec['versionName'],
                'versionCode':rec['versionCode'],'sizeBytes':rec['sizeBytes'],
                'historicalNames':[a.get('originalName','') for a in aliases],
                'aliasCount':len(aliases)}

    def list_builds(self, offset=0,limit=100):
        if not isinstance(offset,int) or not isinstance(limit,int) or offset<0 or not 1<=limit<=100:
            raise ValueError('Invalid pagination bounds')
        recs=self.reader.list_records()
        return {'total':len(recs),'results':[self._brief(r) for r in recs[offset:offset+limit]]}

    def search(self,query,limit=25):
        if not isinstance(query,str) or not query.strip() or not 1<=limit<=100:
            raise ValueError('Invalid search query or limit')
        return [self._brief(r) for r in self.reader.search(query)[:limit]]

    def inspect(self,sha):
        if not isinstance(sha,str) or not SHA_RE.fullmatch(sha):
            raise ValueError('Invalid APK sha256')
        return self.reader.inspect_zip(sha)

    def verify(self,sha):
        if not isinstance(sha,str) or not SHA_RE.fullmatch(sha):
            raise ValueError('Invalid APK sha256')
        return self.reader.verify(sha)

    def read_range(self,sha,offset,length):
        if not isinstance(sha,str) or not SHA_RE.fullmatch(sha):
            raise ValueError('Invalid APK sha256')
        if not isinstance(offset,int) or not isinstance(length,int) or isinstance(offset,bool) or isinstance(length,bool) or offset<0 or not 1<=length<=MAX_TOOL_BYTES:
            raise ValueError('Invalid range offset or length')
        r=self.reader._find(sha)
        if offset>=r['sizeBytes'] or length>r['sizeBytes']-offset:
            raise ValueError('Range outside source APK')
        with self.reader._open() as z:
            parts=self.reader._parts(z,r)
            reader=ChunkReader(_ZipChunkSource(z),parts)
            reader.seek(offset)
            part=reader.read(length)
            if len(part)!=length:raise ValueError('Short APK range')
            return {'sha256':sha,'offset':offset,'bytesRead':length,
                    'dataBase64':base64.b64encode(part).decode('ascii'),
                    'rangeSha256':hashlib.sha256(part).hexdigest(),
                    'chunksRead':len(reader.touched),'chunksTotal':len(parts),
                    'fullFileVerified':False,'deleteAuthorized':False}

    def preview_entry(self,sha,entry,offset,length):
        if not isinstance(sha,str) or not SHA_RE.fullmatch(sha):
            raise ValueError('Invalid APK sha256')
        if not isinstance(offset,int) or not isinstance(length,int) or offset<0 or not 1<=length<=MAX_TOOL_BYTES:
            raise ValueError('Invalid range offset or length')
        if not isinstance(entry,str) or not entry or len(entry)>1024:
            raise ValueError('Invalid ZIP entry name')
        record=self.reader._find(sha)
        with self.reader._open() as z:
            parts=self.reader._parts(z,record)
            reader=ChunkReader(_ZipChunkSource(z),parts)
            with zipfile.ZipFile(reader,'r') as apk:
                info=apk.getinfo(entry)
                if info.is_dir() or offset>=info.file_size or length>info.file_size-offset:
                    raise ValueError('Range outside APK ZIP entry')
                with apk.open(info) as source:
                    if offset:
                        # ZipExtFile is seekable; seek may decompress earlier bytes internally.
                        source.seek(offset)
                    data=source.read(length)
            if len(data)!=length:raise ValueError('Short ZIP entry range')
            return {'sha256':sha,'entry':entry,'offset':offset,'bytesRead':length,
                    'dataBase64':base64.b64encode(data).decode('ascii'),
                    'rangeSha256':hashlib.sha256(data).hexdigest(),
                    'chunksRead':len(reader.touched),'chunksTotal':len(parts),
                    'fullFileVerified':False,'entryCrcFullyVerified':False,
                    'deleteAuthorized':False}

    def materialize(self,sha):
        if not isinstance(sha,str) or not SHA_RE.fullmatch(sha):
            raise ValueError('Invalid APK sha256')
        target=self.export_dir/f'{sha}.apk'
        if target.exists():
            d=digest(target)
            expected=self.reader._find(sha)
            if d['sha256']!=sha or d['sizeBytes']!=expected['sizeBytes']:
                raise ValueError('Existing APK export is corrupt; never overwrite')
            return {'sha256':sha,'filePath':str(target),'bytesExported':d['sizeBytes'],
                    'fullFileVerified':True,'reusedExistingExport':True,'deleteAuthorized':False}
        result=self.reader.export_exact(sha,target)
        return {'sha256':sha,'filePath':str(target),'bytesExported':result['bytesExported'],
                'fullFileVerified':True,'reusedExistingExport':False,'deleteAuthorized':False}

    def stats(self):
        with self.reader._open() as z:
            records=self.reader.list_records()
            chunks=[i for i in z.infolist() if i.filename.startswith('vault/chunks/') and i.filename.endswith('.chunk')]
            logical=sum(r['sizeBytes'] for r in records)
            physical=sum(i.file_size for i in chunks)
            return {'builds':len(records),'logicalBytes':logical,'physicalChunkBytes':physical,
                    'savedBytes':logical-physical,'chunkObjects':len(chunks),
                    'doesNotCountReplicas':True,'deleteAuthorized':False}

