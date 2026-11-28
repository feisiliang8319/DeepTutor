"""Regression: a later text review must not remove already integrated images."""
import json
import sqlite3
import pytest
from deeptutor.education.application.scienceqa_image_documents import MISSING, OLD_LICENSE, restore_image_document
from deeptutor.education.application.scienceqa_context_reviews import build,sha
from deeptutor.education.tests import test_scienceqa_context_reviews as fixture

def test_context_then_lecture_preserves_integrated_images(tmp_path,monkeypatch):
    text=('# Fixture\nEntries: 2\n'+OLD_LICENSE+'\nProblems whose original figure is not bundled here: 1\n\n---\n'+fixture.TEXT[fixture.TEXT.index('## earth'):])
    text=text.replace('**Note:** the original problem includes a figure that is not bundled in this knowledge base.',MISSING)
    monkeypatch.setattr(fixture,'TEXT',text)
    base=fixture.fixture(tmp_path)
    with sqlite3.connect(base/'catalog.sqlite3') as db:
        row=json.loads(db.execute("select data_json from records where id='0'").fetchone()[0])
        row['metadata']['original_image']={'qid':'1','split':'test','record_id':row['id'],
            'source_sha256':row['source_sha256'],'raw_sha256':row['raw_sha256'],'sha256':'a'*64}
        db.execute('update records set data_json=? where id=?',(json.dumps(row),'0'))
    summary=json.loads((base/'summary.json').read_text());summary.update(scienceqa_images_in_kb_documents=True,catalog_sha256=sha((base/'catalog.sqlite3').read_bytes()))
    (base/'summary.json').write_text(json.dumps(summary))
    with sqlite3.connect(base/'catalog.sqlite3') as db:rows=[json.loads(x[0]) for x in db.execute('select data_json from records')]
    expected=restore_image_document(text,rows)
    recipe,_=fixture.recipe(base,tmp_path);result=build(base,recipe,tmp_path/'snapshots');first=tmp_path/'snapshots'/result['snapshot_id']
    revised=(first/'revised-documents/fixture.md').read_text()
    assert revised==expected.replace('Old date.','Correct date.')
    assert json.loads((first/'revised-documents.json').read_text())[0]['expected_current_sha256']==sha(expected)
    last=fixture.lecture(first,tmp_path,'First old lecture.','Reviewed lecture.','later')
    after=(last/'revised-documents/fixture.md').read_text()
    assert after==revised.replace('First old lecture.','Reviewed lecture.')
    assert json.loads((last/'revised-documents.json').read_text())[0]['expected_current_sha256']==sha(revised)
    with sqlite3.connect(last/'catalog.sqlite3') as db:
        current=json.loads(db.execute("select data_json from records where id='0'").fetchone()[0])
        assert current['approval']=='unreviewed' and current['state']=='needs_repair'
        assert current['metadata']['original_image']==rows[0]['metadata']['original_image']
    # No silent double insertion or contradictory source binding is accepted.
    with pytest.raises(ValueError):restore_image_document(expected,rows)
    rows[0]['metadata']['original_image']['qid']='2'
    with pytest.raises(ValueError):restore_image_document(text,rows)
