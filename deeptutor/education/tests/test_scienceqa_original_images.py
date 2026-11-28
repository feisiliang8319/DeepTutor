import io
import json
from pathlib import Path
import sqlite3
import warnings
import zipfile

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from deeptutor.education.application import scienceqa_original_images as recovery, stock_reader
from deeptutor.education.application.content_stock import process
from deeptutor.education.api.app import create_app
from deeptutor.education.tests.test_web_loop import web_db
from deeptutor.education.tests.test_free_learning_accounts import accounts, headers


def png():
    output = io.BytesIO()
    Image.new('RGB', (4, 3), 'green').save(output, format='PNG')
    return output.getvalue()


def source():
    return ('Problems in this file: 1\n## geography · grade2 · Q1\n'
            '**Grade:** grade2\n> original problem includes a figure that is not bundled\n'
            '### Question\nWhich place?\n\n**Options:**\n- A\n- B\n'
            '**Correct answer:** A\n\n### Explanation\nLook north.\n')


def stage(tmp_path):
    raw = tmp_path/'input/scienceqa/raw'
    raw.mkdir(parents=True)
    (raw/'scienceqa-test.md').write_text(source())
    report = process(tmp_path/'input', tmp_path/'content-stock/snapshots')
    root = tmp_path/'content-stock'
    (root/'current.json').write_text(json.dumps({'snapshot_id':report['snapshot_id']}))
    folder = root/'snapshots'/report['snapshot_id']
    return root, folder


def attach(folder):
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        row = json.loads(db.execute('SELECT data_json FROM records').fetchone()[0])
        blob = png()
        binding = dict(sha256=recovery.sha(blob), bytes=len(blob), record_id=row['id'],
                       source_sha256=row['source_sha256'], raw_sha256=row['raw_sha256'],
                       review_status='recovered_pending_visual_review')
        row['metadata']['original_image'] = binding
        db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(row),row['id']))
    asset = folder/'scienceqa-original-images'/(binding['sha256']+'.png')
    asset.parent.mkdir()
    asset.write_bytes(blob)
    return row, asset


def test_binding_uses_immutable_source_not_later_corrected_prompt(tmp_path):
    _, folder = stage(tmp_path)
    problems = {'1':dict(question='Which place?',hint='',choices=['A','B'],answer=0,grade='grade2')}
    _, bound = recovery.bind_records(folder,problems)
    assert len(bound)==1
    # A current curated prompt may differ; original span remains the binding.
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        row=bound['1'];row['prompt']='Curated wording.'
        db.execute('UPDATE records SET data_json=?',(json.dumps(row),))
    summary=json.loads((folder/'summary.json').read_text())
    summary['catalog_sha256']=recovery.file_sha(folder/'catalog.sqlite3')
    (folder/'summary.json').write_text(json.dumps(summary))
    assert recovery.bind_records(folder,problems)[1]['1']['prompt']=='Curated wording.'
    problems['1']['choices'].reverse()
    with pytest.raises(ValueError,match='mismatch'): recovery.bind_records(folder,problems)


def test_source_span_corruption_rejected(tmp_path):
    _,folder=stage(tmp_path)
    obj=next((folder/'objects').glob('*.md'));obj.write_text('changed')
    with pytest.raises(ValueError,match='document changed'):
        recovery.bind_records(folder,{'1':{}})


def test_extracts_declared_original_only_and_decodes_pixels():
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        z.writestr('train/1/image.png',png())
        z.writestr('train/1/solution.png',b'not an image')
        z.writestr('../../outside',b'ignored')
    with zipfile.ZipFile(stream) as z:
        blob,info=recovery.read_original(z,'1',dict(split='train',image='image.png'))
        assert blob==png() and (info['width'],info['height'])==(4,3)
        for name in ('../image.png','solution.png'):
            with pytest.raises(ValueError):recovery.read_original(z,'1',dict(split='train',image=name))
        with pytest.raises(ValueError,match='Missing'):recovery.read_original(z,'2',dict(split='train',image='image.png'))


def test_duplicate_zip_member_and_symlink_rejected():
    stream=io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',UserWarning)
        with zipfile.ZipFile(stream,'w') as z:
            for _ in range(2):z.writestr('train/1/image.png',png())
    with zipfile.ZipFile(stream) as z:
        with pytest.raises(ValueError,match='duplicate'):recovery.read_original(z,'1',dict(split='train',image='image.png'))
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        info=zipfile.ZipInfo('train/1/image.png');info.external_attr=0o120777<<16
        z.writestr(info,b'/private/other')
    with zipfile.ZipFile(stream) as z:
        with pytest.raises(ValueError,match='Unsafe'):recovery.read_original(z,'1',dict(split='train',image='image.png'))


@pytest.mark.parametrize('blob',[b'not png',png()[:30]])
def test_invalid_or_truncated_png_rejected(blob):
    with pytest.raises((ValueError,OSError,SyntaxError)):recovery.decode_png(blob)


def test_original_source_pin_cannot_be_changed_by_receipt(tmp_path):
    (tmp_path/'problems.json').write_text('{}')
    (tmp_path/'problems.json.receipt.json').write_text(json.dumps({'bytes':2,'sha256':recovery.sha('{}')}))
    with pytest.raises(ValueError,match='source/receipt changed'):recovery.verify_sources(tmp_path)


def test_image_reader_integrity_and_preserved_gates(tmp_path):
    root,folder=stage(tmp_path);row,asset=attach(folder)
    assert stock_reader.figure(root,row['id'])==png()
    current=stock_reader.record(root,row['id'])
    assert current['approval']=='unreviewed' and 'missing_figure' in current['issues']
    assert current['rights']=='source_claim_only' and current['grade_assignment'] is None
    assert stock_reader.records(root,'scienceqa','',0,'recovered')['total']==1
    with pytest.raises(HTTPException):stock_reader.records(root,'scienceqa','',0,'published')
    asset.write_bytes(b'changed')
    with pytest.raises(HTTPException) as exc:stock_reader.figure(root,row['id'])
    assert exc.value.status_code==503


def test_image_route_denies_student_parent_anonymous_before_asset_lookup(web_db,accounts):
    _,folder=stage(Path(web_db).parent);row,_=attach(folder)
    client=TestClient(create_app(web_db,account_access=accounts[2]))
    path='/api/edu/content-admin/stock/records/'+row['id']+'/figure'
    assert client.get(path).status_code==401
    assert client.get(path,headers=headers(accounts)).status_code==403
    response=client.get(path,headers=headers(accounts,'dtu-parent'))
    assert response.status_code==200 and response.content==png()
    assert response.headers['cache-control']=='private, no-store'
    accounts[0]['dtu-parent']['role']='parent'
    assert client.get(path,headers=headers(accounts,'dtu-parent')).status_code==403


def test_missing_image_is_not_silently_replaced(tmp_path):
    root,folder=stage(tmp_path)
    row=stock_reader.records(root,'','',0)['items'][0]
    with pytest.raises(HTTPException) as exc:stock_reader.figure(root,row['id'])
    assert exc.value.status_code==404


def test_symlink_and_wrong_row_binding_are_rejected(tmp_path):
    root,folder=stage(tmp_path);row,asset=attach(folder)
    # Use a distinct generated snapshot fixture for each mutation.
    other=tmp_path/'outside.png';other.write_bytes(png())
    asset.rename(asset.with_suffix('.saved'))
    asset.symlink_to(other)
    with pytest.raises(HTTPException) as exc:stock_reader.figure(root,row['id'])
    assert exc.value.status_code==503
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        row['metadata']['original_image']['record_id']='f'*64
        db.execute('UPDATE records SET data_json=?',(json.dumps(row),))
    with pytest.raises(HTTPException) as exc:stock_reader.figure(root,row['id'])
    assert exc.value.status_code==503
