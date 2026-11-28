import json,sqlite3
import pytest
from deeptutor.education.application.math_image_documents import restore_image_document,strip_image_document
from deeptutor.education.application.math_reasoning_reviews import build,sha
from deeptutor.education.application.content_stock import parse_file
from deeptutor.education.tests.test_math_reasoning_reviews import fixture

def test_later_reasoning_review_preserves_integrated_figures(tmp_path):
    raw,review=fixture();filename='harp-counting-and-probability.md';source_path='harp-competition/raw/'+filename
    rows=parse_file('harp-competition',filename,raw);source=sha(raw)
    for i,row in enumerate(rows):
        row.update(id=str(i),library='harp-competition',source_path=source_path,source_sha256=source,raw_sha256=sha(raw[row['start']:row['end']]),state='needs_repair',approval='unreviewed')
    first=rows[0];first['metadata']['rendered_diagrams']=[{'record_id':first['id'],'field':'prompt','ordinal':0,'source_sha256':source,'raw_sha256':first['raw_sha256'],'code_sha256':sha('inert'),'sha256':'a'*64}]
    rendered=restore_image_document(raw,rows);assert strip_image_document(rendered)==raw
    base=tmp_path/'base';base.mkdir();(base/'objects').mkdir()
    for text in [raw,rendered]:(base/'objects'/(sha(text)+'.md')).write_text(text)
    with sqlite3.connect(base/'catalog.sqlite3') as db:
        db.execute('create table records(id text primary key,data_json text)');db.executemany('insert into records values(?,?)',[(r['id'],json.dumps(r)) for r in rows])
    (base/'summary.json').write_text(json.dumps({'snapshot_id':'base','catalog_sha256':sha((base/'catalog.sqlite3').read_bytes()),'committed_batches':1,'math_rendered_images_in_kb_documents':True}))
    (base/'math-image-revised-documents.json').write_text(json.dumps([{'source_path':source_path,'revised_sha256':sha(rendered)}]))
    recipe=tmp_path/'recipe.json';recipe.write_text(json.dumps({'library':'harp-competition','records':[{**review,**{k:first[k] for k in ['id','source_path','source_sha256','raw_sha256']}}]}))
    result=build(base,recipe,tmp_path/'out');target=tmp_path/'out'/result['snapshot_id']
    after=(target/'math-reasoning-revised-documents'/filename).read_text()
    assert after==rendered.replace('An invalid argument.','A checked argument.')
    assert result['changed_documents'][0]['expected_current_sha256']==sha(rendered)
    assert json.loads((target/'math-image-revised-documents.json').read_text())[0]['revised_sha256']==sha(after)
    with sqlite3.connect(target/'catalog.sqlite3') as db:current=json.loads(db.execute('select data_json from records where id=?',('0',)).fetchone()[0])
    assert current['approval']=='unreviewed' and current['metadata']['rendered_diagrams']==first['metadata']['rendered_diagrams']
    with pytest.raises(ValueError):restore_image_document(raw.replace('[asy]inert[/asy]','[asy]changed[/asy]'),rows)
    with pytest.raises(ValueError):strip_image_document(rendered.replace('<!-- /deeptutor:source-figure -->',''))
