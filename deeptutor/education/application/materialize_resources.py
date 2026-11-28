"""Explicit current-stock archival; no pointer changes, database writes or GC.

Run: python -B -m deeptutor.education.application.materialize_resources
     --stock-root /absolute/path/to/content-stock
"""
import argparse
import hashlib
import os
import re
import json
from pathlib import Path
import sqlite3

from .content_resources import archive_record, _directory, _read_at, _publish, MAX_IMAGE, PNG
from .stock_reader import snapshot


def materialize(stock_root):
    stock_root = Path(stock_root)
    if not stock_root.is_absolute():
        raise ValueError('--stock-root must be absolute')
    current = snapshot(stock_root)
    if current is None:
        raise ValueError('Explicit stock root has no current catalog')
    folder, report = current
    def file_hash(path):
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
        return digest.hexdigest()
    catalog_sha=file_hash(folder/'catalog.sqlite3')
    if report.get('catalog_sha256',catalog_sha)!=catalog_sha:
        raise ValueError('Declared catalog integrity mismatch')
    summary_sha=file_hash(folder/'summary.json')
    count = 0
    refs = set()
    records = {}
    required_evidence = set()
    required_sources = set()
    def evidence_hashes(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {'package_sha256', 'proof_sha256'}:
                    if not isinstance(item,str) or not re.fullmatch('[0-9a-f]{64}',item):
                        raise ValueError('Invalid proof identity')
                    required_evidence.add(item)
                elif isinstance(item,(dict,list)):
                    evidence_hashes(item)
        elif isinstance(value,list):
            for item in value:evidence_hashes(item)
    with sqlite3.connect((folder/'catalog.sqlite3').as_uri()+'?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        for identity, raw in db.execute('SELECT id,data_json FROM records ORDER BY id'):
            row = json.loads(raw)
            if row.get('id') != identity:
                raise ValueError('Catalog record identity mismatch')
            # Preserve all record states, including duplicate/HOLD/unreviewed.
            digest = archive_record(stock_root, folder, row)['record_sha256']
            refs.add(digest)
            records[identity] = digest
            required_sources.add(row['source_sha256'])
            evidence_hashes(row.get('metadata',{}))
            count += 1
    # Preserve exact original sources, review ledgers, packages/proofs and summary.
    # A JSON record alone does not preserve the bytes addressed by provenance.
    objects = []
    for path in sorted(folder.rglob('*')):
        if path.is_symlink():
            raise ValueError('Snapshot ancillary path is a symlink')
        if path.is_dir():
            continue
        rel = path.relative_to(folder)
        if str(rel) in {'catalog.sqlite3', 'catalog.sqlite3-wal', 'catalog.sqlite3-shm'}:
            continue
        fd = _directory(folder, list(rel.parts[:-1]))
        try:
            blob = _read_at(fd, rel.name)
        finally:
            os.close(fd)
        digest = hashlib.sha256(blob).hexdigest()
        if rel.parts[0]=='objects' and re.fullmatch('[0-9a-f]{64}',path.stem) and path.stem!=digest:
            raise ValueError('Original source object changed')
        image = rel.parts[0] in {'scienceqa-original-images', 'math-rendered-images', 'historical-original-images'} and rel.name == digest+'.png'
        if image and (not blob.startswith(PNG) or not 0 < len(blob) <= MAX_IMAGE):
            raise ValueError('Invalid ancillary PNG')
        category = 'assets' if image else 'objects'
        _publish(stock_root, category, digest, blob)
        objects.append({'original_path': str(rel), 'kind': category, 'sha256': digest, 'bytes': len(blob)})
    copied_hashes={item['sha256'] for item in objects}
    if required_evidence-copied_hashes:
        raise ValueError('Required package/proof bytes are missing')
    if required_sources-copied_hashes:
        raise ValueError('Required original source bytes are missing')
    manifest = {'schema_version': 1, 'snapshot_id': report['snapshot_id'],
                'original_summary': report, 'records': records, 'ancillary_objects': objects}
    manifest_bytes = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    _publish(stock_root, 'manifests', manifest_sha, manifest_bytes)
    if snapshot(stock_root)[0] != folder or file_hash(folder/'catalog.sqlite3')!=catalog_sha or file_hash(folder/'summary.json')!=summary_sha:
        raise ValueError('Current pointer changed during materialization; re-run')
    return {'schema_version': 1, 'snapshot_id': report['snapshot_id'],
            'records_verified': count, 'unique_record_manifests': len(refs),
            'store': str(stock_root/'resources'), 'manifest_sha256': manifest_sha,
            'ancillary_objects_verified': len(objects), 'garbage_collection': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock-root', required=True)
    args = parser.parse_args()
    print(json.dumps(materialize(args.stock_root), sort_keys=True))


if __name__ == '__main__':
    main()
