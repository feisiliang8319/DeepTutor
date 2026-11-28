"""Recover declared ScienceQA originals into an immutable, unapproved stock snapshot.

No network, account, academic-record, RAG or active-pointer writes. The existing
missing-figure issue remains until a separate visual/content review clears it.
"""
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import warnings
import zipfile

from PIL import Image
from .content_stock import parse_file

COMMIT = '2cbf8318e07b9ece895bb2ae605e71e38d623264'
LICENSE_URL = f'https://github.com/lupantech/ScienceQA/blob/{COMMIT}/LICENSE-DATA'
PINNED = {
    'problems.json': (31529211, '4d9b598da966d9736dd79e430a97da861a2216aeb7483a5092350e823ab20ce7'),
    'LICENSE-DATA': (19071, 'fae845447443179ecda7a2cdaf6f305e92fe8fc1b7e0c5a8f39a2e4d5de9bfce'),
    'train.zip': (628681062, '7ceb1b8c5be72cc144d53b2aaf53a3a08f4c33c3151356f607b07cc1d58d6386'),
    'val.zip': (209680739, 'c9bcad55c656b654c266bc7f3f2cb44c517624a8d2ece1985c704a22354e8a8d'),
    'test.zip': (206009461, '0c6acb9379caf5d5d43b2898aa74bd885f48c84c964243fcd924889a733e05cf'),
}
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 20_000_000


def sha(blob):
    return hashlib.sha256(blob.encode() if isinstance(blob, str) else blob).hexdigest()


def file_sha(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Expected regular file: {path.name}')
    return path


def verify_sources(root):
    root = Path(root).resolve(strict=True)
    for name, (size, digest) in PINNED.items():
        path = regular(root / name)
        receipt = json.loads(regular(root / (name + '.receipt.json')).read_text())
        url = (f'https://scienceqa.s3.us-west-1.amazonaws.com/images/{name}' if name.endswith('.zip')
               else f'https://raw.githubusercontent.com/lupantech/ScienceQA/{COMMIT}/' +
               ('data/scienceqa/' if name == 'problems.json' else '') + name)
        if (path.stat().st_size != size or file_sha(path) != digest or
            receipt.get('sha256') != digest or receipt.get('bytes') != size or
            receipt.get('upstream_commit') != COMMIT or receipt.get('url') != url):
            raise ValueError('Original source/receipt changed: ' + name)
    return json.loads((root / 'problems.json').read_text())


def normalized(value):
    # Historical stock stores source newlines as literal backslash-n.
    return value.replace('\\n', '\n').strip()


def bind_records(base, problems):
    """Match upstream against immutable source spans, not subsequently edited text."""
    summary = json.loads(regular(base / 'summary.json').read_text())
    if summary['snapshot_id'] != base.name or file_sha(regular(base / 'catalog.sqlite3')) != summary['catalog_sha256']:
        raise ValueError('Base catalog changed')
    with sqlite3.connect((base / 'catalog.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        rows = [json.loads(v[0]) for v in db.execute("SELECT data_json FROM records WHERE library='scienceqa'")]
    if len(rows) != len(problems):
        raise ValueError('ScienceQA population mismatch')
    documents, parsed, bound = {}, {}, {}
    for row in rows:
        match = re.search(r'(?:^| · )Q([0-9]+)$', row['title'])
        if not match or match[1] not in problems or match[1] in bound:
            raise ValueError('Missing or duplicate source QID')
        qid = match[1]
        source_sha = row['source_sha256']
        if not re.fullmatch('[a-f0-9]{64}', source_sha):
            raise ValueError('Invalid source hash')
        if source_sha not in documents:
            blob = regular(base / 'objects' / (source_sha + '.md')).read_bytes()
            if sha(blob) != source_sha:
                raise ValueError('Original document changed')
            documents[source_sha] = blob.decode()
            parsed[source_sha] = {r['start']: r for r in parse_file('scienceqa', Path(row['source_path']).name, blob.decode())}
        raw = documents[source_sha][row['start']:row['end']]
        original = parsed[source_sha].get(row['start'])
        if sha(raw) != row['raw_sha256'] or not original or original['end'] != row['end'] or original['title'] != row['title']:
            raise ValueError('Original source span changed')
        upstream = problems[qid]
        prompt = (upstream['hint'] + '\n\n' if upstream['hint'] else '') + upstream['question']
        answer = upstream['answer']
        if type(answer) is not int or not 0 <= answer < len(upstream['choices']):
            raise ValueError('Invalid original answer index')
        if (normalized(original['prompt']) != normalized(prompt) or
            [normalized(s) for s in original['options']] != [normalized(s) for s in upstream['choices']] or
            normalized(original['answer']) != normalized(upstream['choices'][answer]) or
            original['source_grade'] != upstream['grade']):
            raise ValueError('Upstream question/choices/answer/grade mismatch: Q' + qid)
        if 'original_image' in row['metadata']:
            raise ValueError('Image already bound; explicit revision required')
        bound[qid] = row
    return summary, bound


def decode_png(blob):
    if not 0 < len(blob) <= MAX_BYTES:
        raise ValueError('Image size exceeds limit')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(blob)) as im:
            if im.format != 'PNG' or im.width * im.height > MAX_PIXELS or im.n_frames != 1:
                raise ValueError('Unsupported image format, dimensions or animation')
            dimensions = im.size
            im.verify()
        with Image.open(io.BytesIO(blob)) as im:
            im.load()  # Decode pixels as well as validating PNG structure/CRC.
    return dimensions


def read_original(archive, qid, problem):
    split, name = problem['split'], problem['image']
    if split not in ('train', 'val', 'test') or name != 'image.png' or not re.fullmatch('[0-9]+', qid):
        raise ValueError('Unsupported original image path')
    member = f'{split}/{qid}/{name}'
    matches = [info for info in archive.infolist() if info.filename == member]
    if len(matches) != 1:
        raise ValueError('Missing or duplicate ZIP member: ' + member)
    info = matches[0]
    mode = info.external_attr >> 16
    if (info.is_dir() or stat.S_ISLNK(mode) or info.flag_bits & 1 or
        not 0 < info.file_size <= MAX_BYTES or info.compress_size == 0 or
        info.file_size / info.compress_size > 2000):
        raise ValueError('Unsafe ZIP member: ' + member)
    with archive.open(info) as handle:
        blob = handle.read(MAX_BYTES + 1)
    if len(blob) != info.file_size:
        raise ValueError('Truncated or oversized ZIP member')
    width, height = decode_png(blob)
    return blob, {'member': member, 'sha256': sha(blob), 'bytes': len(blob), 'width': width, 'height': height}


def verify_candidate(base, target):
    """Read back every asset and prove only original_image metadata was added."""
    manifest = json.loads(regular(target / 'scienceqa-image-recovery.json').read_text())
    summary = json.loads(regular(target / 'summary.json').read_text())
    if (manifest['base_snapshot_id'] != base.name or summary['snapshot_id'] != target.name or
        file_sha(target / 'catalog.sqlite3') != summary['catalog_sha256']):
        raise ValueError('Candidate identity/catalog mismatch')
    expected = {r['record_id']: r for r in manifest['bindings']}
    if len(expected) != len(manifest['bindings']):
        raise ValueError('Duplicate binding')
    checked = set()
    with sqlite3.connect((base / 'catalog.sqlite3').as_uri() + '?mode=ro', uri=True) as old, \
         sqlite3.connect((target / 'catalog.sqlite3').as_uri() + '?mode=ro', uri=True) as new:
        if new.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Candidate integrity failure')
        for before, after in zip(old.execute('SELECT data_json FROM records ORDER BY id'), new.execute('SELECT data_json FROM records ORDER BY id'), strict=True):
            a, b = json.loads(before[0]), json.loads(after[0])
            binding = expected.get(a['id'])
            if binding:
                if b['metadata'].pop('original_image', None) != binding:
                    raise ValueError('Binding mismatch')
                digest = binding['sha256']
                if not re.fullmatch('[a-f0-9]{64}', digest):
                    raise ValueError('Invalid image digest')
                path = target / 'scienceqa-original-images' / (digest + '.png')
                if digest not in checked:
                    if file_sha(regular(path)) != digest:
                        raise ValueError('Recovered image changed')
                    checked.add(digest)
            if a != b:
                raise ValueError('Unrelated record fields changed')
    # All pre-existing artifacts remain byte-identical, except derived catalog/summary.
    preserved = 0
    for path in base.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected source symlink')
        if path.is_file() and path.name not in ('catalog.sqlite3', 'summary.json'):
            if file_sha(path) != file_sha(regular(target / path.relative_to(base))):
                raise ValueError('Existing stock artifact changed')
            preserved += 1
    if len(expected) != summary['scienceqa_original_images_recovered'] or len(checked) != manifest['unique_images']:
        raise ValueError('Recovery count mismatch')
    return {'snapshot_id': target.name, 'recovered_references': len(expected), 'unique_images': len(checked),
            'preserved_artifacts': preserved, 'all_other_record_fields_unchanged': True,
            'formal_items_created': 0, 'approval_changes': 0}


def build(base, sources, output):
    base, sources, output = Path(base).resolve(strict=True), Path(sources).resolve(strict=True), Path(output).resolve()
    problems = verify_sources(sources)
    summary, bound = bind_records(base, problems)
    if len(problems) != 21208:
        raise ValueError('Pinned inventory changed')
    identity = sha(json.dumps({'base': base.name, 'processor': file_sha(Path(__file__)), 'sources': PINNED}, sort_keys=True))
    target = output / identity
    if target.exists():
        return {**verify_candidate(base, target), 'replayed': True}
    # Refuse all symlinks before copy; copy2 creates independent files, no hardlinks.
    if any(p.is_symlink() for p in base.rglob('*')):
        raise ValueError('Unexpected source symlink')
    shutil.copytree(base, target)
    images = target / 'scienceqa-original-images'
    images.mkdir()
    bindings, no_image_held, split_counts = [], [], Counter()
    with ExitStack() as stack:
        archives = {s: stack.enter_context(zipfile.ZipFile(sources / (s + '.zip'))) for s in ('train', 'val', 'test')}
        db = stack.enter_context(sqlite3.connect(target / 'catalog.sqlite3'))
        for qid, row in bound.items():
            problem = problems[qid]
            if problem['image'] is None:
                if 'missing_figure' in row['issues']:
                    no_image_held.append({'qid': qid, 'record_id': row['id'], 'reason': 'Original source declares no image; visual-reference issue retained for review.'})
                continue
            blob, info = read_original(archives[problem['split']], qid, problem)
            binding = {**info, 'record_id': row['id'], 'qid': qid, 'split': problem['split'],
                       'source_sha256': row['source_sha256'], 'raw_sha256': row['raw_sha256'],
                       'upstream_commit': COMMIT, 'problems_sha256': PINNED['problems.json'][1],
                       'archive_sha256': PINNED[problem['split'] + '.zip'][1],
                       'license': 'CC BY-NC-SA 4.0', 'license_url': LICENSE_URL,
                       'attribution': 'ScienceQA dataset (Lu et al.); original third-party notices retained in source images.',
                       'transformation': 'Original image bytes; no edit or crop.',
                       'review_status': 'recovered_pending_visual_review', 'approval': 'unchanged'}
            asset = images / (info['sha256'] + '.png')
            if asset.exists():
                if file_sha(asset) != info['sha256']:
                    raise ValueError('Image digest collision')
            else:
                with asset.open('xb') as handle:
                    handle.write(blob)
            row['metadata'] = {**row['metadata'], 'original_image': binding}
            db.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(row, ensure_ascii=False), row['id']))
            bindings.append(binding)
            split_counts[problem['split']] += 1
        db.commit()
    if len(bindings) != 10332 or dict(split_counts) != {'train': 6218, 'val': 2097, 'test': 2017}:
        raise ValueError('Pinned original-image population changed')
    for name in PINNED:
        shutil.copy2(sources / (name + '.receipt.json'), target / ('scienceqa-' + name + '.receipt.json'))
    shutil.copy2(sources / 'LICENSE-DATA', target / 'scienceqa-LICENSE-DATA.txt')
    manifest = {'schema_version': 1, 'base_snapshot_id': base.name, 'snapshot_id': identity,
                'bindings': bindings, 'unique_images': len({b['sha256'] for b in bindings}),
                'split_counts': dict(split_counts), 'unresolved_source_image_absence': no_image_held,
                'source_questions_verified': len(bound), 'all_original_review_gates_retained': True}
    (target / 'scienceqa-image-recovery.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    report = {**summary, 'snapshot_id': identity, 'base_snapshot_id': base.name,
              'created_at': datetime.now(timezone.utc).isoformat(),
              'catalog_sha256': file_sha(target / 'catalog.sqlite3'), 'committed_batches': summary['committed_batches'] + 1,
              'scienceqa_original_images_recovered': len(bindings), 'scienceqa_original_images_visual_reviewed': 0,
              'scienceqa_original_image_source_absence': len(no_image_held)}
    (target / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return {**verify_candidate(base, target), 'replayed': False}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--sources', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.sources, args.output), indent=2))
