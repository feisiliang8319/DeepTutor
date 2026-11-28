"""Source-bound family teaching overlays; never modify stock or assessment approval."""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import sqlite3

from fastapi import HTTPException

HEX = re.compile(r'[a-f0-9]{64}')
MEDIA = {'family-png': 'image/png', 'family-jpg': 'image/jpeg',
         'family-svg': 'image/svg+xml', 'family-webp': 'image/webp', 'family-pdf': 'application/pdf'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_digest(row):
    return digest(json.dumps(row, ensure_ascii=False, sort_keys=True).encode())


def confined(base, name):
    rel = Path(name)
    if rel.is_absolute() or '..' in rel.parts:
        raise ValueError('Unsafe relative resource')
    p = base / rel
    if p.is_symlink() or not p.resolve().is_relative_to(base.resolve()) or not p.is_file():
        raise ValueError('Unavailable stable resource')
    return p


@lru_cache(maxsize=4)
def verified_manifest(path, stamp, database_stamp):
    # Cache includes inode, size, mtime and ctime: a replaced or edited file is rechecked.
    p = Path(path)
    manifest = json.loads(p.read_text())
    if manifest['schema'] != 1 or manifest['formal_assessment_approved'] is not False:
        raise ValueError('Invalid family review manifest')
    db = confined(p.parent, 'reviews.sqlite3')
    if digest(db.read_bytes()) != manifest['database_sha256']:
        raise ValueError('Family review database changed')
    return manifest


def file_stamp(p):
    s = p.stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def release(stock_root):
    root = stock_root / 'resources/family-reviewed'
    pointer = root / 'current.json'
    if not pointer.exists():
        if root.exists():
            raise HTTPException(503, 'Reviewed family material pointer is missing')
        return None
    try:
        if root.is_symlink() or not root.resolve().is_relative_to(stock_root.resolve()):
            raise ValueError('Unsafe review root')
        if pointer.is_symlink():
            raise ValueError('Unsafe review pointer')
        binding = json.loads(pointer.read_text())
        version = binding['version']
        if not re.fullmatch(r'v[0-9]+', version):
            raise ValueError('Invalid family review version')
        manifest_path = confined(root, version + '/manifest.json')
        if digest(manifest_path.read_bytes()) != binding['manifest_sha256']:
            raise ValueError('Family review manifest changed')
        db = confined(manifest_path.parent, 'reviews.sqlite3')
        manifest = verified_manifest(str(manifest_path), file_stamp(manifest_path), file_stamp(db))
        return manifest_path.parent, manifest
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise HTTPException(503, 'Reviewed family materials require operator verification') from None


def checked_review(row, source_sha256, data_json):
    """Validate the source and approval scope before using any reviewed fields."""
    if source_sha256 != source_digest(row):
        raise ValueError('Original record changed after review')
    result = json.loads(data_json)
    if result['id'] != row['id'] or result['library'] != row['library']:
        raise ValueError('Invalid review identity')
    if result['formal_assessment_approved'] is not False or result['human_teacher_signature'] is not False:
        raise ValueError('Unexpected approval scope')
    return result


def find(stock_root, row):
    current = release(stock_root)
    if current is None:
        return None
    folder, manifest = current
    try:
        with sqlite3.connect((folder/'reviews.sqlite3').as_uri()+'?mode=ro&immutable=1', uri=True) as db:
            value = db.execute('SELECT source_sha256,data_json FROM reviews WHERE id=?', (row['id'],)).fetchone()
        if value is None:
            return None
        result = checked_review(row, value[0], value[1])
        return result, folder
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise HTTPException(503, 'Reviewed material no longer matches its source') from None


def detail(stock_root, row, snapshot_id):
    found = find(stock_root, row)
    if found is None:
        return None
    review, _ = found
    fields = ('id', 'library', 'kind', 'source_grade', 'source_difficulty', 'approval', 'rights')
    output = {k: row.get(k) for k in fields}
    output.update({k:v for k,v in review.items() if k != 'asset_bindings'})
    output['snapshot_id'] = snapshot_id
    output['source_name'] = Path(row.get('source_path','')).name
    output['original_source_approval_changed'] = False
    return output


def brief(stock_root, row):
    found = find(stock_root, row)
    if found is None:
        return {}
    review, _ = found
    prompt = review['prompt'].split('## 题目',1)[-1].strip()
    if review['library'] in ('math-competition', 'harp-competition') and review.get('knowledge_points'):
        # The material list is plain text. A truncated TeX formula is not a
        # faithful preview, so summarize the reviewed learning topics there.
        preview = '学习主题：' + '；'.join(review['knowledge_points'])
        preview = preview[:300]
    else:
        preview = re.sub(r'[#*]+|（见配图）','',prompt)[:300]
    return {'title':review['title'], 'preview':preview,
            'state':'family_ai_reviewed' if review['family_use_approved'] else 'needs_fact_check'}


def figure(stock_root, row, kind, key):
    found = find(stock_root, row)
    if found is None:
        return None
    review, folder = found
    if kind not in MEDIA or not HEX.fullmatch(key):
        raise HTTPException(404, 'Image is not part of this reviewed teaching material')
    matches = [b for b in review['asset_bindings'] if b['kind']==kind and b['sha256']==key]
    if not review['family_use_approved'] or not matches:
        raise HTTPException(404, 'Image is not attached to this reviewed material')
    try:
        binding = matches[0]
        if any(b['path']!=binding['path'] for b in matches):
            raise ValueError('Conflicting image bindings')
        path = confined(folder, binding['path'])
        data = path.read_bytes()
        if digest(data) != key or len(data) != binding['bytes']:
            raise ValueError('Changed reviewed image')
        return data
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'Reviewed image requires operator verification') from None
