"""Immutable source records and PNG bytes independent of stock snapshots.

Only issuance and the explicit materializer write here. Readers never repair a
damaged canonical object or substitute newer source material.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid

from fastapi import HTTPException

PNG = b'\x89PNG\r\n\x1a\n'
MAX_IMAGE = 20 * 1024 * 1024


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value):
        raise ValueError('Invalid content identity')
    return value


def _directory(root, parts, *, create=False):
    """Pin every directory with no-follow descriptors, including the stock root."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _location(kind, digest):
    _digest(digest)
    return ['resources', kind, 'sha256', digest[:2]], digest + ('.png' if kind == 'assets' else '.json' if kind in {'records', 'manifests'} else '.bin')


def _read_at(fd, name):
    file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(file_fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('Content is not a regular file')
        data = stream.read(32 * 1024 * 1024 + 1)
        if len(data) > 32 * 1024 * 1024:
            raise ValueError('Content exceeds size limit')
        return data


def _read(root, kind, digest):
    parts, name = _location(kind, digest)
    fd = _directory(root, parts)
    try:
        data = _read_at(fd, name)
    finally:
        os.close(fd)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Canonical content changed')
    return data


def _publish(root, kind, digest, data):
    if hashlib.sha256(data).hexdigest() != _digest(digest):
        raise ValueError('Publication digest mismatch')
    parts, name = _location(kind, digest)
    fd = _directory(root, parts, create=True)
    lock = None
    try:
        lock = os.open('.publish.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise ValueError('Publication lock is not a regular file')
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            existing = _read_at(fd, name)
        except FileNotFoundError:
            temp = '.pending-' + uuid.uuid4().hex
            out = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            with os.fdopen(out, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.rename(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
            existing = _read_at(fd, name)
        if existing != data:
            raise ValueError('Existing immutable resource differs')
    finally:
        if lock is not None:
            os.close(lock)
        os.close(fd)


def read_png(root, digest, size, *, legacy_path=None, legacy_root=None):
    """Fall back only when the canonical object is absent, never when corrupt."""
    try:
        _digest(digest)
        if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_IMAGE:
            raise ValueError('Invalid PNG size')
        try:
            data = _read(root, 'assets', digest)
        except FileNotFoundError:
            if legacy_path is None:
                raise
            path, boundary = Path(legacy_path), Path(legacy_root)
            if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(boundary.resolve()):
                raise ValueError('Unsafe legacy image path')
            relative = path.relative_to(boundary)
            fd = _directory(boundary, list(relative.parts[:-1]))
            try:
                data = _read_at(fd, relative.name)
            finally:
                os.close(fd)
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest or not data.startswith(PNG):
            raise ValueError('PNG bytes changed')
        return data
    except (OSError, ValueError, TypeError):
        raise HTTPException(503, 'Content image is unavailable or changed') from None


def bindings(row):
    """Keep per-record semantic bindings; a code hash is not a PNG digest."""
    if not isinstance(row, dict) or not isinstance(row.get('metadata', {}), dict):
        raise ValueError('Invalid source metadata')
    metadata = row.get('metadata', {})
    values = []
    seen = {}
    _digest(row.get('id'))
    _digest(row.get('source_sha256'))
    _digest(row.get('raw_sha256'))
    for kind, field, collection, directory in (
        ('original', 'sha256', [metadata['original_image']] if metadata.get('original_image') else [], 'scienceqa-original-images'),
        ('diagram', 'code_sha256', metadata.get('rendered_diagrams', []), 'math-rendered-images'),
        ('source', 'sha256', metadata.get('source_images', []), 'historical-original-images'),
    ):
        if not isinstance(collection, list):
            raise ValueError('Invalid image collection')
        for binding in collection:
            if not isinstance(binding, dict):
                raise ValueError('Invalid image binding')
            _digest(binding.get(field))
            _digest(binding.get('sha256'))
            if binding.get('record_id') != row.get('id') or any(binding.get(k) != row.get(k) for k in ('source_sha256', 'raw_sha256')):
                raise ValueError('Invalid source binding')
            if kind == 'source' and binding.get('original_image_sha256') != binding['sha256']:
                raise ValueError('Source image changed')
            key = (kind, binding[field])
            # Repeated occurrences may differ in role and position, but never
            # in their actual PNG/source binding or other provenance fields.
            comparable = {k: v for k, v in binding.items() if k not in {'field', 'ordinal'}}
            if key in seen and seen[key] != comparable:
                raise ValueError('Conflicting source bindings')
            seen[key] = comparable
            values.append((kind, binding[field], binding, directory))
    return values


def archive_record(stock_root, folder, row):
    """Archive the entire unmodified record (including rights, holds and proofs)."""
    try:
        _digest(row['id'])
        for _, _, binding, directory in bindings(row):
            digest = binding['sha256']
            data = read_png(stock_root, digest, binding['bytes'], legacy_path=Path(folder)/directory/(digest+'.png'), legacy_root=folder)
            _publish(stock_root, 'assets', digest, data)
        data = json.dumps({'schema_version': 1, 'record': row}, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        digest = hashlib.sha256(data).hexdigest()
        _publish(stock_root, 'records', digest, data)
        return {'schema_version': 1, 'record_sha256': digest}
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'Source resource archival failed') from None


def read_record(stock_root, ref, identity):
    try:
        if not isinstance(ref, dict) or ref.get('schema_version') != 1:
            raise ValueError('Unsupported resource reference')
        data = json.loads(_read(stock_root, 'records', ref['record_sha256']))
        row = data['record']
        if data['schema_version'] != 1 or row['id'] != identity:
            raise ValueError('Resource belongs to another record')
        bindings(row)
        return row
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'Source resource is unavailable or changed') from None
