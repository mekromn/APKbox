#!/usr/bin/env python3
"""Fail-closed, portable SHA-256 migration evidence ledger for APKbox artifacts.

This tool DOES NOT transfer, delete, or authorize deletion of Library files.
Source and independently recovered destination must both be readable local files.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone

SCHEMA = 'apkbox-library-migration/v1'

def digest(path: Path):
    h = hashlib.sha256()
    size = 0
    with path.open('rb') as fp:
        for block in iter(lambda: fp.read(4 * 1024 * 1024), b''):
            h.update(block)
            size += len(block)
    return {'sha256': h.hexdigest(), 'sizeBytes': size}

def receipt(source, recovered, library_id, apk_record_id, retrieval_proof):
    """Record independent byte verification, not a claim based on metadata alone."""
    src = Path(source)
    dst = Path(recovered)
    if not src.is_file() or not dst.is_file():
        raise ValueError('Both original Library bytes and separately recovered APK bytes are required')
    if src.resolve() == dst.resolve() or os.path.samefile(src, dst):
        raise ValueError('Recovered artifact must be a different file from the original')
    for field, value in [('library_id', library_id), ('apk_record_id', apk_record_id), ('retrieval_proof', retrieval_proof)]:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{field} is required')
    a = digest(src)
    b = digest(dst)
    if a != b:
        raise ValueError('RECOVERY FAILED: SHA-256 or byte-size mismatch; original MUST remain active')
    return {
        'schema': SCHEMA,
        'verifiedAt': datetime.now(timezone.utc).isoformat(),
        'libraryFileId': library_id,
        'apkRecordId': apk_record_id,
        'originalName': src.name,
        'sha256': a['sha256'],
        'sizeBytes': a['sizeBytes'],
        'retrievalProof': retrieval_proof,
        'recoveredFileName': dst.name,
        'roundTripVerified': True,
        'cleanupDecision': 'KEEP',
        'recommendationEligible': False,
        'dependencyReviewRequired': True,
        'deleteAuthorized': False,
        'note': 'Evidence only: does not certify durable availability, approve deletion, or replace user consent.'
    }

def save_receipt(path, data):
    target = Path(path)
    if target.exists():
        raise FileExistsError('Refusing to overwrite an existing recovery receipt')
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8') as fp:
        json.dump(data, fp, indent=2, sort_keys=True)
        fp.write('\n')

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', required=True, help='Materialized original Library APK')
    ap.add_argument('--recovered', required=True, help='Independently pulled/reconstructed APKbox APK')
    ap.add_argument('--library-id', required=True)
    ap.add_argument('--apk-record-id', required=True)
    ap.add_argument('--retrieval-proof', required=True, help='Durable bridge job ID or readback record')
    ap.add_argument('--receipt', required=True)
    a = ap.parse_args()
    save_receipt(a.receipt, receipt(a.source, a.recovered, a.library_id, a.apk_record_id, a.retrieval_proof))
    print('Round-trip SHA-256 verified. Original retained; deletion NOT authorized.')

if __name__ == '__main__':
    main()
