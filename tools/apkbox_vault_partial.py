#!/usr/bin/env python3
"""Read APK ZIP entries directly from SHA-256-verified APKbox vault chunks.

The APK file is virtual and seekable. ZIP central directory and selected
entries are read on demand; no full APK materialization is required.
A partial operation proves *read chunk* hashes, not the whole APK hash.
"""
import argparse
import bisect
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import zipfile

from apkbox_vault_direct import (
    _open_index, _parse_manifest, _read_small, MAX_APK, SHA, RECORD,
)

MAX_ENTRY_BYTES = 1024 * 1024 * 1024


def _record_and_manifest(archive, record_id):
    if not isinstance(record_id, str) or not RECORD.fullmatch(record_id) or record_id in (".", ".."):
        raise ValueError("Unsafe APK record ID")
    matches = [r for r in _open_index(archive) if r.get("id") == record_id]
    if len(matches) != 1:
        raise KeyError("Missing or ambiguous APK record ID")
    record = matches[0]
    if not SHA.fullmatch(str(record.get("sha256", "")).lower()):
        raise ValueError("Invalid original APK SHA-256")
    parts = _parse_manifest(_read_small(archive, f'vault/manifests/{record_id}.apkm', 12 + 1_000_000 * 36))
    total = sum(size for _, size in parts)
    if total > MAX_APK or record.get("sizeBytes", total) != total:
        raise ValueError("APK manifest size mismatch")
    return record, parts


class ChunkedApkReader(io.RawIOBase):
    """Read-only random-access APK view; verifies each referenced chunk before use."""

    def __init__(self, backup_zip, parts):
        super().__init__()
        self.backup = backup_zip
        self.parts = parts
        self.offsets = [0]
        for _, size in parts:
            self.offsets.append(self.offsets[-1] + size)
        self.length = self.offsets[-1]
        self.position = 0
        self.cache_index = -1
        self.cache_chunk = b''
        self.touched = set()

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_SET:
            pos = offset
        elif whence == os.SEEK_CUR:
            pos = self.position + offset
        elif whence == os.SEEK_END:
            pos = self.length + offset
        else:
            raise ValueError("Invalid seek origin")
        if pos < 0:
            raise ValueError("Cannot seek before start of APK")
        self.position = pos
        return pos

    def _load(self, index):
        if self.cache_index == index:
            return self.cache_chunk
        sha, size = self.parts[index]
        member = f'vault/chunks/{sha[:2]}/{sha}.chunk'
        try:
            info = self.backup.getinfo(member)
        except KeyError:
            raise ValueError(f'Missing required APKbox chunk {sha}') from None
        if info.file_size != size:
            raise ValueError(f'Chunk size mismatch {sha}')
        chunk = self.backup.read(info)
        if len(chunk) != size or hashlib.sha256(chunk).hexdigest() != sha:
            raise ValueError(f'Chunk SHA-256 verification failed {sha}')
        self.cache_index = index
        self.cache_chunk = chunk
        self.touched.add(index)
        return chunk

    def read(self, n=-1):
        if self.closed:
            raise ValueError("Reading from closed APK view")
        remaining = max(0, self.length - self.position)
        if n is None or n < 0:
            n = remaining
        else:
            n = min(n, remaining)
        if n == 0:
            return b''
        result = bytearray()
        while n:
            index = bisect.bisect_right(self.offsets, self.position) - 1
            if not 0 <= index < len(self.parts):
                raise ValueError("Invalid APK chunk offset")
            chunk = self._load(index)
            start = self.position - self.offsets[index]
            part = chunk[start:start+n]
            if not part:
                raise ValueError("Invalid APK chunk read")
            result.extend(part)
            self.position += len(part)
            n -= len(part)
        return bytes(result)

    def readinto(self, b):
        chunk = self.read(len(b))
        b[:len(chunk)] = chunk
        return len(chunk)


def inspect_apk_entries(backup, record_id):
    with zipfile.ZipFile(backup, 'r') as vault:
        record, parts = _record_and_manifest(vault, record_id)
        reader = ChunkedApkReader(vault, parts)
        with zipfile.ZipFile(reader, 'r') as apk:
            entries = [{
                'name': info.filename,
                'compressedBytes': info.compress_size,
                'uncompressedBytes': info.file_size,
                'crc32': f'{info.CRC:08x}',
            } for info in apk.infolist()]
        return {
            'apkRecordId': record_id,
            'expectedApkSha256': record['sha256'],
            'entries': entries,
            'chunksRead': len(reader.touched),
            'chunksTotal': len(parts),
            'fullApkVerified': False,
            'note': 'Only referenced chunks were SHA-256 checked; full APK checksum not asserted.',
        }


def extract_apk_entry(backup, record_id, entry_name, output):
    target = Path(output)
    if target.exists():
        raise FileExistsError(target)
    if not target.parent.is_dir():
        raise FileNotFoundError(target.parent)
    with zipfile.ZipFile(backup, 'r') as vault:
        record, parts = _record_and_manifest(vault, record_id)
        reader = ChunkedApkReader(vault, parts)
        with zipfile.ZipFile(reader, 'r') as apk:
            try:
                info = apk.getinfo(entry_name)
            except KeyError:
                raise KeyError(f'APK ZIP entry does not exist: {entry_name}') from None
            if info.is_dir():
                raise ValueError('Directories are not file extraction targets')
            if info.file_size > MAX_ENTRY_BYTES:
                raise ValueError('APK ZIP entry exceeds extraction size limit')
            fd, temporary = tempfile.mkstemp(prefix='.apkbox-entry-', dir=target.parent)
            try:
                size = 0
                with os.fdopen(fd, 'wb') as dest, apk.open(info) as source:
                    while True:
                        buf = source.read(256 * 1024)
                        if not buf:
                            break
                        size += len(buf)
                        if size > MAX_ENTRY_BYTES:
                            raise ValueError('APK entry exceeds extraction size limit')
                        dest.write(buf)
                    dest.flush()
                    os.fsync(dest.fileno())
                if size != info.file_size:
                    raise ValueError('APK entry truncated')
                # zipfile validates the entry's CRC; chunk SHA-256 checks validate touched data.
                os.link(temporary, target)
            finally:
                os.unlink(temporary)
        return {
            'apkRecordId': record_id,
            'entry': entry_name,
            'bytesExtracted': size,
            'expectedApkSha256': record['sha256'],
            'chunksRead': len(reader.touched),
            'chunksTotal': len(parts),
            'fullApkVerified': False,
            'entryCrc32Verified': True,
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backup', required=True)
    p.add_argument('--record-id', required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--list-entries', action='store_true')
    g.add_argument('--extract-entry')
    p.add_argument('--output')
    args = p.parse_args()
    if args.list_entries:
        result = inspect_apk_entries(args.backup, args.record_id)
    else:
        if not args.output:
            p.error('--output is required for --extract-entry')
        result = extract_apk_entry(args.backup, args.record_id, args.extract_entry, args.output)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
