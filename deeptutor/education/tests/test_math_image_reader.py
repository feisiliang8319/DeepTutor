import hashlib,json,sqlite3
from pathlib import Path
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from deeptutor.education.application import stock_reader
from deeptutor.education.api.app import create_app
from deeptutor.education.tests.test_stock_reader import stage
from deeptutor.education.tests.test_scienceqa_original_images import png
from deeptutor.education.tests.test_web_loop import web_db
from deeptutor.education.tests.test_free_learning_accounts import accounts,headers

CODE='c'*64
def fixture(tmp_path):
    root,report=stage(tmp_path);folder=root/'snapshots'/report['snapshot_id']
    row=stock_reader.record(root,stock_reader.records(root,'','',0)['items'][0]['id'])
    digest=hashlib.sha256(png()).hexdigest();assets=folder/'math-rendered-images';assets.mkdir();asset=assets/(digest+'.png');asset.write_bytes(png())
    binding={'record_id':row['id'],'source_sha256':row['source_sha256'],'raw_sha256':row['raw_sha256'],'code_sha256':CODE,'sha256':digest,'bytes':len(png()),'field':'prompt','ordinal':0,'review_status':'rendered_pending_visual_review'}
    row['metadata']['rendered_diagrams']=[binding]
    with sqlite3.connect(folder/'catalog.sqlite3') as db:db.execute('update records set data_json=?',(json.dumps(row),))
    return root,folder,row,asset

def test_math_images_are_filtered_without_changing_approval(tmp_path):
    root,folder,row,asset=fixture(tmp_path)
    assert stock_reader.figure(root,row['id'],CODE)==png()
    listing=stock_reader.records(root,'math-competition','',0,'recovered')
    assert listing['total']==1 and listing['items'][0]['rendered_diagram_count']==1
    assert not listing['items'][0]['image_recovered']
    assert stock_reader.record(root,row['id'])==row
    with pytest.raises(HTTPException) as missing:stock_reader.figure(root,row['id'],'d'*64)
    assert missing.value.status_code==404

@pytest.mark.parametrize('kind',['bytes','source','record','conflict','symlink'])
def test_tampered_math_image_or_binding_is_rejected(tmp_path,kind):
    root,folder,row,asset=fixture(tmp_path)
    if kind=='bytes':asset.write_bytes(b'changed')
    elif kind=='symlink':
        other=tmp_path/'synthetic.png';other.write_bytes(png());asset.rename(asset.with_suffix('.saved'));asset.symlink_to(other)
    else:
        binding=row['metadata']['rendered_diagrams'][0]
        if kind=='source':binding['raw_sha256']='f'*64
        if kind=='record':binding['record_id']='f'*64
        if kind=='conflict':row['metadata']['rendered_diagrams'].append({**binding,'sha256':'e'*64})
        with sqlite3.connect(folder/'catalog.sqlite3') as db:db.execute('update records set data_json=?',(json.dumps(row),))
    with pytest.raises(HTTPException) as exc:stock_reader.figure(root,row['id'],CODE)
    assert exc.value.status_code==503

def test_math_image_route_requires_admin_before_lookup(web_db,accounts):
    root,folder,row,asset=fixture(Path(web_db).parent)
    client=TestClient(create_app(web_db,account_access=accounts[2]));path='/api/edu/content-admin/stock/records/'+row['id']+'/figures/'+CODE
    assert client.get(path).status_code==401
    assert client.get(path,headers=headers(accounts)).status_code==403
    response=client.get(path,headers=headers(accounts,'dtu-parent'))
    assert response.status_code==200 and response.content==png()
    assert response.headers['cache-control']=='private, no-store' and response.headers['x-content-type-options']=='nosniff'
    accounts[0]['dtu-parent']['role']='parent'
    assert client.get(path,headers=headers(accounts,'dtu-parent')).status_code==403

def test_invalid_diagram_identifier_never_becomes_a_path(tmp_path):
    root,folder,row,asset=fixture(tmp_path)
    with pytest.raises(HTTPException) as exc:stock_reader.figure(root,row['id'],'../outside')
    assert exc.value.status_code==400
