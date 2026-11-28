"""Reapply source-bound original images after later ScienceQA text reviews.

This changes neither catalog question fields nor assessment approval.
The caller enables it only for an image-integrated snapshot.
"""
from pathlib import Path
import hashlib
import re

MISSING = '> **Note:** the original problem includes a figure that is not bundled in this knowledge base. Do not answer as if the figure were visible; say the image is unavailable.'
HEADER = re.compile(r'^## (?P<title>[^\n]+ · Q(?P<qid>\d+))\n', re.M)
OLD_LICENSE = ('Thought Chains for Science Question Answering*, NeurIPS 2022). Repo license: MIT;\n'
               'dataset released for non-commercial research/education use.')
NEW_LICENSE = ('Thought Chains for Science Question Answering*, NeurIPS 2022).\n'
               'Dataset and original figures: CC BY-NC-SA 4.0; the repository code license does not replace the data license.\n'
               'Source revision: `2cbf8318e07b9ece895bb2ae605e71e38d623264`.\n'
               '[Dataset license](https://github.com/lupantech/ScienceQA/blob/2cbf8318e07b9ece895bb2ae605e71e38d623264/LICENSE-DATA); '
               'original third-party notices remain in the images. Question and answer review remains pending.')

def sha(data):
    return hashlib.sha256(data).hexdigest()

def rewrite_header(text, count):
    head, body = text.split('\n---\n', 1)
    old_count = f'Problems whose original figure is not bundled here: {count}'
    if not (head.count(OLD_LICENSE) == 1 and head.count(old_count) == 1): raise ValueError('ScienceQA source image document mismatch')
    new_count = f'Original figures restored from the pinned dataset: {count} (visual and teaching review pending).'
    revised = head.replace(OLD_LICENSE, NEW_LICENSE, 1).replace(old_count, new_count, 1)
    if not (revised.replace(NEW_LICENSE, OLD_LICENSE, 1).replace(new_count, old_count, 1) == head): raise ValueError('ScienceQA source image document mismatch')
    return revised+'\n---\n'+body

def rewrite(text, records):
    """Require a bijection of current question sections and catalog question IDs."""
    headers = list(HEADER.finditer(text))
    if not headers or len(headers) != len(records): raise ValueError('Question count changed')
    seen = set()
    pieces = [text[:headers[0].start()]]
    changed = []
    for i, h in enumerate(headers):
        qid = h['qid']
        if not (qid not in seen and qid in records): raise ValueError(f'Unexpected or repeated Q{qid}')
        seen.add(qid)
        record = records[qid]
        if not (record['title'] == h['title']): raise ValueError(f'Title mismatch Q{qid}')
        block = text[h.start():headers[i + 1].start() if i + 1 < len(headers) else len(text)]
        binding = record['metadata'].get('original_image')
        if binding:
            if not (block.count(MISSING) == 1): raise ValueError(f'Expected original missing-image notice Q{qid}')
            if not (binding['qid'] == qid and binding['record_id'] == record['id']): raise ValueError('ScienceQA source image document mismatch')
            if not (binding['source_sha256'] == record['source_sha256']): raise ValueError('ScienceQA source image document mismatch')
            if not (binding['raw_sha256'] == record['raw_sha256']): raise ValueError('ScienceQA source image document mismatch')
            if not (re.fullmatch('[a-f0-9]{64}', binding['sha256'])): raise ValueError('ScienceQA source image document mismatch')
            url = f"/api/v1/knowledge/scienceqa/files/figures/{binding['sha256']}.png"
            replacement = (
                f'> **Original figure:** ScienceQA Q{qid} ({binding["split"]}), '
                'CC BY-NC-SA 4.0; original third-party notices retained. '
                'Image restored from the original dataset; question and answer review remains pending. '
                'A text-only retrieval result does not establish that the image has been inspected.\n\n'
                f'![ScienceQA Q{qid} original figure]({url})'
            )
            result = block.replace(MISSING, replacement, 1)
            if not (result.replace(replacement, MISSING, 1) == block): raise ValueError('ScienceQA source image document mismatch')
            changed.append({'id': record['id'], 'qid': qid, 'image_sha256': binding['sha256'],
                            'original_block_sha256': sha(block.encode()), 'revised_block_sha256': sha(result.encode()),
                            'url': url})
            pieces.append(result)
        else:
            pieces.append(block)
    if not (seen == set(records)): raise ValueError('ScienceQA source image document mismatch')
    return ''.join(pieces), changed

def restore_image_document(text, rows):
    records = {row['title'].rsplit(' · Q', 1)[1]: row for row in rows}
    if len(records) != len(rows):
        raise ValueError('Duplicate ScienceQA question identity')
    revised, bindings = rewrite(text, records)
    return rewrite_header(revised, len(bindings))
