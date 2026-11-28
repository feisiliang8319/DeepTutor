"""Source-bound original explanations for empty ScienceQA answer rationales.

Original source identity, answers, lectures, figure requirements and academic
approvals are retained. A source-defect note has a separate answer hold; it is
counted separately from an authored explanation and cannot clear other gates.
"""
from collections import Counter
from datetime import datetime,timezone
import hashlib,json,re,shutil,sqlite3
from pathlib import Path
from .content_stock import parse_file,state

def sha(value):return hashlib.sha256(value.encode() if isinstance(value,str) else value).hexdigest()

def source_issue(review):
    """Accept an explicit source-defect review, never infer approval from text."""
    issue=review.get('source_issue_review')
    if issue is None:return None
    if (not isinstance(issue,dict) or issue.get('status')!='answer_on_hold'
        or issue.get('code') not in {'missing_figure','missing_passage','incomplete_figure','ambiguous_answer','invalid_inference','source_fact_error','scope_mismatch'}
        or any(not isinstance(issue.get(k),str) or not issue[k].strip() or '\n' in issue[k] for k in ('reason_en','reason_zh','required_action'))
        or not review['explanation_after'].startswith('DeepTutor authored explanation; pending educator review.\n\nSOURCE REVIEW HOLD: '+issue['reason_en']+'\n\n')):
        raise ValueError('Invalid source issue review or missing visible hold')
    return issue

def patch_document(filename,text,reviews):
    selected={r['source_title']:r for r in reviews}
    if len(selected)!=len(reviews):raise ValueError('Duplicate explanation target')
    before=parse_file('scienceqa',filename,text);edits=[]
    for row in before:
        r=selected.get(row['title'])
        if r is None:continue
        if row['explanation'] or any(row[k]!=r[k+'_before'] for k in ('prompt','options','answer','explanation')):
            raise ValueError('Missing explanation source changed')
        value=r['explanation_after']
        if not isinstance(value,str) or not value.strip() or re.search(r'^#{1,3} |^---\s*$',value,re.M):
            raise ValueError('Invalid explanation text')
        block=text[row['start']:row['end']]
        headers=list(re.finditer(r'^### Explanation\n',block,re.M))
        if headers:
            if len(headers)!=1:raise ValueError('Ambiguous explanation section')
            m=re.search(r'(^### Explanation\n)(.*?)(?=^### |^## |^---\s*$|\Z)',block,re.M|re.S)
            if m is None or m[2].strip():raise ValueError('Explanation section is not empty')
            block=block[:m.end(1)]+'\n'+value+'\n\n'+block[m.end(2):]
        else:
            end=re.search(r'\n---\s*\Z',block)
            if end is None:raise ValueError('Missing question terminator')
            block=block[:end.start()]+'\n### Explanation\n\n'+value+'\n'+block[end.start():]
        edits.append((row['start'],row['end'],block))
    if len(edits)!=len(reviews):raise ValueError('Explanation targets missing')
    result=text
    for start,end,block in reversed(edits):result=result[:start]+block+result[end:]
    for old,new in zip(before,parse_file('scienceqa',filename,result),strict=True):
        review=selected.get(old['title'])
        for key in old.keys()|new.keys():
            if key in ('start','end'):continue
            expected=old.get(key)
            if review and key=='explanation':expected=review['explanation_after']
            if review and key=='issues':expected=[i for i in old['issues'] if i!='missing_explanation']
            if new.get(key)!=expected:raise ValueError('Unrelated parsed data changed: '+key)
    return result

def replay_missing_explanations(filename,text,rows):
    reviews=[]
    for row in rows:
        r=row['metadata'].get('missing_explanation_review')
        if not r:continue
        if source_issue(r) and ('source_answer_on_hold' not in row['issues'] or row['state'] not in {'needs_fact_check','duplicate'}):
            raise ValueError('Previous source issue hold was cleared')
        if (r['record_id']!=row['id'] or r['source_title']!=row['title']
            or any(r[k]!=row[k] for k in ('source_path','source_sha256','raw_sha256'))
            or r['explanation_after']!=row['explanation']
            or any(r[k+'_before']!=row[k] for k in ('prompt','options','answer'))):
            raise ValueError('Previous missing explanation provenance changed')
        reviews.append(r)
    return patch_document(filename,text,reviews) if reviews else text

def build(base,recipe_path,kb_root,output):
    base=Path(base).resolve();recipe_path=Path(recipe_path);kb_root=Path(kb_root).resolve()
    summary=json.loads((base/'summary.json').read_text());recipe=json.loads(recipe_path.read_text())
    if base.name!=summary['snapshot_id'] or sha((base/'catalog.sqlite3').read_bytes())!=summary['catalog_sha256'] or recipe['base_snapshot']!=base.name:
        raise ValueError('Base snapshot changed')
    reviews={r['record_id']:r for r in recipe['records']}
    if recipe['library']!='scienceqa' or not 0<len(reviews)<=1000 or len(reviews)!=len(recipe['records']) or len(reviews)!=recipe['expected_changed_records']:
        raise ValueError('Unexpected explanation population')
    with sqlite3.connect((base/'catalog.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        rows=[json.loads(x[0]) for x in db.execute("SELECT data_json FROM records WHERE library='scienceqa'")]
    if len(rows)!=recipe['expected_total_records'] or sum(not r['explanation'].strip() for r in rows)!=recipe['expected_missing_before']:
        raise ValueError('Explanation inventory changed')
    by_id={r['id']:r for r in rows};chosen={}
    for key,r in reviews.items():
        source_issue(r)
        row=by_id.get(key)
        if (not row or row['title']!=r['source_title'] or not r.get('references') or r.get('approval')!='unreviewed'
                or any(row[k]!=r[k] for k in ('source_path','source_sha256','raw_sha256'))
                or any(row[k]!=r[k+'_before'] for k in ('prompt','options','answer','explanation'))
                or row['explanation'] or 'missing_explanation' not in row['issues']
                or any(k in row['metadata'] for k in ('individual_context_review','individual_explanation_review','missing_explanation_review'))):
            raise ValueError('Stale or overlapping explanation review')
        blob=(base/'objects'/(row['source_sha256']+'.md')).read_bytes()
        if sha(blob)!=row['source_sha256'] or sha(blob.decode()[row['start']:row['end']])!=row['raw_sha256']:
            raise ValueError('Immutable source changed')
        chosen[key]=row
    documents={};manifest=[]
    for source_path in sorted({r['source_path'] for r in reviews.values()}):
        path=kb_root/source_path
        if path.is_symlink() or not path.resolve().is_relative_to(kb_root):raise ValueError('Source escaped knowledge root')
        text=path.read_text();parsed={r['title']:r for r in parse_file('scienceqa',path.name,text)}
        current_rows=[r for r in rows if r['source_path']==source_path]
        # Bind all current substantive content, not just the selected questions.
        if set(parsed)!={r['title'] for r in current_rows}:raise ValueError('Current source titles changed')
        for row in current_rows:
            if any(parsed[row['title']][k]!=row[k] for k in ('prompt','options','answer','explanation','lecture')):
                raise ValueError('Live source and stock content disagree')
        selected=[r for r in reviews.values() if r['source_path']==source_path]
        revised=patch_document(path.name,text,selected);documents[path.name]=revised
        manifest.append(dict(source_path=source_path,expected_current_sha256=sha(text),revised_sha256=sha(revised),changed_explanations=len(selected)))
    identity=sha(json.dumps(dict(base=base.name,recipe=sha(recipe_path.read_bytes()),processor=sha(Path(__file__).read_bytes())),sort_keys=True));target=Path(output)/identity
    # Prior batches' objects and per-record provenance remain immutable. Only
    # this processor's derived publication payload is regenerated for the batch.
    def previous_payload(directory,names):
        return {'missing-explanation-documents','missing-explanation-documents.json'} & set(names) if Path(directory)==base else set()
    shutil.copytree(base,target,ignore=previous_payload)
    corrected=target/'missing-explanation-documents';corrected.mkdir(exist_ok=False)
    for name,text in documents.items():(corrected/name).write_text(text);(target/'objects'/(sha(text)+'.md')).write_text(text)
    with sqlite3.connect(target/'catalog.sqlite3') as db:
        for key,row in chosen.items():
            r=reviews[key];row['explanation']=r['explanation_after'];row['issues']=[i for i in row['issues'] if i!='missing_explanation']
            row['metadata']={**row['metadata'],'missing_explanation_review':{**r,'recipe_sha256':sha(recipe_path.read_bytes())}}
            if source_issue(r):
                if 'source_answer_on_hold' not in row['issues']:row['issues'].append('source_answer_on_hold')
                if row['state']!='duplicate':row['state']='needs_fact_check'
            elif row['state']=='needs_repair':row['state']=state(row)
            db.execute('UPDATE records SET state=?,data_json=? WHERE id=?',(row['state'],json.dumps(row,ensure_ascii=False),key))
        db.commit()
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Catalog integrity failed')
        changed=0
        with sqlite3.connect((base/'catalog.sqlite3').as_uri()+'?mode=ro',uri=True) as old:
            for a,b in zip(old.execute('SELECT data_json FROM records ORDER BY id'),db.execute('SELECT data_json FROM records ORDER BY id'),strict=True):
                a,b=json.loads(a[0]),json.loads(b[0])
                if a==b:continue
                if a['id'] not in chosen or not {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}<={'explanation','issues','metadata','state'}:
                    raise ValueError('Unrelated record changed')
                expected_issues=[i for i in a['issues'] if i!='missing_explanation']
                if source_issue(reviews[a['id']]) and 'source_answer_on_hold' not in expected_issues:expected_issues.append('source_answer_on_hold')
                if b['issues']!=expected_issues or {k:v for k,v in b['metadata'].items() if k!='missing_explanation_review'}!=a['metadata']:
                    raise ValueError('Unrelated flag or metadata changed')
                changed+=1
        after_rows=[json.loads(r[0]) for r in db.execute("SELECT data_json FROM records WHERE library='scienceqa'")]
        missing=sum(not r['explanation'].strip() for r in after_rows)
        if changed!=len(reviews) or missing!=recipe['expected_missing_after']:raise ValueError('Explanation count mismatch')
        for lib in summary['libraries']:
            if lib['library']=='scienceqa':lib['states']=dict(db.execute("SELECT state,count(*) FROM records WHERE library='scienceqa' GROUP BY state"))
    notes=sum(bool(r['metadata'].get('missing_explanation_review',{}).get('source_issue_review')) for r in after_rows)
    summary.update(snapshot_id=identity,base_snapshot_id=base.name,created_at=datetime.now(timezone.utc).isoformat(),catalog_sha256=sha((target/'catalog.sqlite3').read_bytes()),committed_batches=summary['committed_batches']+1,scienceqa_missing_explanations=missing,scienceqa_source_issue_notes=notes,scienceqa_authored_explanation_fills=sum('missing_explanation_review' in r['metadata'] for r in after_rows)-notes)
    (target/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');(target/'missing-explanation-documents.json').write_text(json.dumps(manifest,indent=2)+'\n');(target/recipe_path.name).write_bytes(recipe_path.read_bytes())
    return dict(snapshot_id=identity,base_snapshot_id=base.name,candidate=str(target),catalog_sha256=summary['catalog_sha256'],changed_records=changed,missing_before=recipe['expected_missing_before'],missing_after=missing,changed_documents=manifest,original_answers_and_approvals_unchanged=True,formal_quiz_added=0)
