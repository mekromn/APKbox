#!/usr/bin/env python3
"""Offline, exact-byte access to APKbox master vault ZIP backups.

Uses only Python standard library. No phone connection, APK execution, or
modification of the source archive. Every chunk and full APK is SHA-256 checked.
"""
import argparse
import hashlib
import json
import os
import re
import struct
import tempfile
import zipfile
from pathlib import Path

MAGIC = b'APKBOXM1'
SHA = re.compile(r'^[0-9a-f]{64}$')
RECORD = re.compile(r'^[A-Za-z0-9._-]{1,128}$')
MAX_METADATA = 32 * 1024 * 1024
MAX_CHUNKS = 1_000_000
MAX_APK = 8 * 1024 * 1024 * 1024
BUFFER = 256 * 1024


def _read_small(archive, name, maximum=MAX_METADATA):
    item = archive.getinfo(name)
    if item.file_size > maximum:
        raise ValueError(f'Metadata exceeds size limit: {name}')
    with archive.open(item) as source:
        data = source.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError(f'Metadata exceeds size limit: {name}')
    return data


def _open_index(archive):
    if len(archive.namelist()) != len(set(archive.namelist())):
        raise ValueError('Ambiguous backup: duplicate ZIP member names')
    marker = json.loads(_read_small(archive, 'backup.json', 8192))
    if marker.get('format') != 'APKBOX_BACKUP_V1':
        raise ValueError('Unsupported APKbox vault backup format')
    index = json.loads(_read_small(archive, 'vault/library.json'))
    records = index.get('records')
    if not isinstance(records, list):
        raise ValueError('Vault has no records list')
    return records


def list_records(backup):
    with zipfile.ZipFile(backup, 'r') as archive:
        records = _open_index(archive)
        for record in records:
            sha = str(record.get('sha256', '')).lower()
            if SHA.fullmatch(sha):
                name = f'vault/provenance/{sha}.json'
                if name in archive.namelist():
                    aliases = json.loads(_read_small(archive, name))
                    if not isinstance(aliases, list):
                        raise ValueError('Invalid APKbox provenance history')
                    record['provenanceAliases'] = [event for event in aliases
                                                   if event.get('apkRecordId') == record.get('id')]
        return records


def search_records(backup, query):
    needle = query.strip().casefold()
    if not needle:
        raise ValueError('Search query must not be empty')
    records = list_records(backup)
    return [r for r in records if needle in json.dumps(r, ensure_ascii=False).casefold()]


def _parse_manifest(data):
    if len(data) < 12 or data[:8] != MAGIC:
        raise ValueError('Bad APKbox chunk manifest magic')
    count = struct.unpack_from('>i', data, 8)[0]
    if not 0 < count <= MAX_CHUNKS or len(data) != 12 + count * 36:
        raise ValueError('Invalid APKbox manifest length/count')
    result = []
    offset = 12
    for _ in range(count):
        digest = data[offset:offset + 32].hex()
        length = struct.unpack_from('>i', data, offset + 32)[0]
        if not 0 < length <= 1024 * 1024:
            raise ValueError('Invalid APKbox chunk size')
        result.append((digest, length))
        offset += 36
    return result


def restore_record(backup, record_id, output):
    if not isinstance(record_id, str) or not RECORD.fullmatch(record_id) or record_id in ('.', '..'):
        raise ValueError('Unsafe APKbox record ID')
    destination = Path(output)
    if destination.exists():
        raise FileExistsError(destination)
    if not destination.parent.is_dir():
        raise FileNotFoundError(destination.parent)
    with zipfile.ZipFile(backup, 'r') as archive:
        records = _open_index(archive)
        matches = [entry for entry in records if entry.get('id') == record_id]
        if not matches:
            raise KeyError(f'APKbox record not found: {record_id}')
        if len(matches) != 1:
            raise ValueError('Ambiguous duplicate record IDs')
        record = matches[0]
        expected = str(record.get('sha256', '')).lower()
        if not SHA.fullmatch(expected):
            raise ValueError('Invalid expected APK SHA-256 in vault index')
        manifest = _parse_manifest(_read_small(archive, f'vault/manifests/{record_id}.apkm', 12 + MAX_CHUNKS * 36))
        logical_bytes = sum(size for _, size in manifest)
        if logical_bytes > MAX_APK:
            raise ValueError('APK exceeds configured maximum recovery size')
        if 'sizeBytes' in record and record['sizeBytes'] != logical_bytes:
            raise ValueError('Record size disagrees with chunk manifest')

        handle, temporary = tempfile.mkstemp(prefix='.apkbox-verify-', suffix='.part', dir=destination.parent)
        try:
            digest = hashlib.sha256()
            total = 0
            with os.fdopen(handle, 'wb') as out:
                for sha, size in manifest:
                    member = f'vault/chunks/{sha[:2]}/{sha}.chunk'
                    try:
                        info = archive.getinfo(member)
                    except KeyError:
                        raise ValueError(f'Missing verified chunk {sha}') from None
                    if info.file_size != size:
                        raise ValueError(f'Incorrect chunk size for {sha}')
                    chunk_hash = hashlib.sha256()
                    remaining = size
                    with archive.open(info) as source:
                        while remaining:
                            block = source.read(min(BUFFER, remaining))
                            if not block:
                                raise ValueError(f'Incomplete chunk {sha}')
                            out.write(block)
                            chunk_hash.update(block)
                            digest.update(block)
                            remaining -= len(block)
                            total += len(block)
                        if source.read(1):
                            raise ValueError(f'Unexpected trailing bytes in chunk {sha}')
                    if chunk_hash.hexdigest() != sha:
                        raise ValueError(f'Chunk SHA-256 mismatch: {sha}')
                out.flush()
                os.fsync(out.fileno())
            if total != logical_bytes or digest.hexdigest() != expected:
                raise ValueError('Full APK size/SHA-256 verification failed')
            # Publish atomically with no overwrite, only after complete verification.
            os.link(temporary, destination)
            return {'apkRecordId': record_id, 'sha256': expected, 'bytesVerified': total,
                    'transport': 'direct-vault-backup', 'verified': True,
                    'deletionAuthorized': False}
        finally:
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup', type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--list', action='store_true')
    group.add_argument('--record-id')
    group.add_argument('--search')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.list:
        print(json.dumps(list_records(args.backup), indent=2))
    elif args.search is not None:
        print(json.dumps(search_records(args.backup, args.search), indent=2))
    else:
        if args.output is None:
            parser.error('--output is required when --record-id is used')
        print(json.dumps(restore_record(args.backup, args.record_id, args.output), indent=2))


if __name__ == '__main__':
    main()
