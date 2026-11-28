"""Read the operator-built stock catalog. Administrator API only."""
import json
from pathlib import Path
import re
import sqlite3
import hashlib
from fastapi import HTTPException

STATES={'duplicate','needs_repair','needs_fact_check','reference_only','needs_curriculum_review'}


def snapshot(root: Path):
    pointer=root/'current.json'
    if not pointer.exists(): return None
    try:
        identity=json.loads(pointer.read_text())['snapshot_id']
        if not isinstance(identity,str) or not re.fullmatch(r'[a-f0-9]{64}',identity): raise ValueError('Bad identity')
        folder=root/'snapshots'/identity
        if folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve()): raise ValueError('Bad path')
        summary=json.loads((folder/'summary.json').read_text())
        if summary['snapshot_id']!=identity: raise ValueError('Mismatched identity')
        if not (folder/'catalog.sqlite3').is_file(): raise ValueError('Missing catalog')
        return folder,summary
    except (OSError,ValueError,KeyError,TypeError):
        raise HTTPException(503,'Stock catalog is incomplete; operator verification required') from None


def summary(root: Path):
    current=snapshot(root)
    if current is None: return {'available':False}
    return {'available':True,**{k:v for k,v in current[1].items() if k!='source_manifest'}}


def records(root: Path, library: str, status: str, page: int, images: str = '', q: str = ''):
    if not 0<=page<=10000 or status not in STATES|{''}: raise HTTPException(400,'Invalid stock filter')
    if images not in ('', 'recovered'): raise HTTPException(400,'Invalid image filter')
    q=q.strip()
    if len(q)>200: raise HTTPException(400,'Stock search is limited to 200 characters')
    current=snapshot(root)
    if current is None: return {'items':[],'total':0,'page':page}
    folder,report=current
    if library not in {r['library'] for r in report['libraries']}|{''}: raise HTTPException(400,'Unknown library')
    query='WHERE 1=1';args=[]
    if library: query+=' AND library=?';args.append(library)
    if status: query+=' AND state=?';args.append(status)
    if images: query+=" AND (json_extract(data_json, '$.metadata.original_image.review_status')='recovered_pending_visual_review' OR json_array_length(data_json, '$.metadata.rendered_diagrams')>0 OR json_array_length(data_json, '$.metadata.source_images')>0)"
    if q:
        question=re.fullmatch(r'(ScienceQA\s+)?Q(\d+)',q,re.I)
        if question:
            suffix=' · Q'+str(int(question[2]))
            query+=" AND substr(json_extract(data_json, '$.title'), -?)=?"
            args.extend([len(suffix),suffix])
            if question[1]:query+=' AND library=?';args.append('scienceqa')
        else:
            # instr treats percent signs, underscores and quotes literally.
            query+=" AND instr(lower(json_extract(data_json, '$.title') || ' ' || json_extract(data_json, '$.prompt')), lower(?))>0"
            args.append(q)
    conn=sqlite3.connect((folder/'catalog.sqlite3').as_uri()+'?mode=ro',uri=True)
    try:
        count=conn.execute('SELECT count(*) FROM records '+query,args).fetchone()[0]
        data=conn.execute('SELECT data_json FROM records '+query+' ORDER BY rowid LIMIT 20 OFFSET ?',[*args,page*20])
        fields=('id','library','title','source_path','source_line','state','issues','source_grade','source_difficulty')
        items=[]
        for (value,) in data:
            row=json.loads(value);items.append({**{k:row[k] for k in fields},'preview':row['prompt'][:360], 'image_recovered': row.get('metadata', {}).get('original_image', {}).get('review_status') == 'recovered_pending_visual_review', 'source_image_count':len(row.get('metadata',{}).get('source_images',[])), 'rendered_diagram_count':len(row.get('metadata',{}).get('rendered_diagrams',[]))})
        return {'items':items,'total':count,'page':page}
    finally: conn.close()


def figure(root: Path, identity: str, code_hash: str | None = None, *, source_hash: str | None = None):
    """Return only a source-bound PNG from the selected immutable snapshot."""
    current = snapshot(root)
    if current is None: raise HTTPException(404, 'Stock catalog unavailable')
    folder, _ = current
    # Resolve the pointer once. Never combine a row from a newer snapshot with
    # an asset from an earlier one during concurrent pointer changes.
    if not re.fullmatch(r'[a-f0-9]{64}', identity): raise HTTPException(400, 'Invalid record')
    with sqlite3.connect((folder/'catalog.sqlite3').as_uri()+'?mode=ro', uri=True) as db:
        result = db.execute('SELECT data_json FROM records WHERE id=?', (identity,)).fetchone()
    if result is None: raise HTTPException(404, 'Stock record not found')
    row = json.loads(result[0])
    if code_hash is not None and source_hash is not None:raise HTTPException(400,'Ambiguous figure kind')
    if source_hash is not None:
        if not re.fullmatch(r'[a-f0-9]{64}',source_hash):raise HTTPException(400,'Invalid source image')
        matches=[b for b in row.get('metadata',{}).get('source_images',[]) if b.get('sha256')==source_hash]
        if not matches:raise HTTPException(404,'Source image is not bound to this record')
        binding=matches[0];directory='historical-original-images'
        fields=('sha256','bytes','record_id','source_sha256','raw_sha256','original_image_sha256')
        if any(any(b.get(k)!=binding.get(k) for k in fields) for b in matches):raise HTTPException(503,'Conflicting source image bindings')
        if binding.get('original_image_sha256')!=source_hash:raise HTTPException(503,'Original source image changed')
    elif code_hash is None:
        binding = row.get('metadata', {}).get('original_image')
        directory = 'scienceqa-original-images'
    else:
        if not re.fullmatch(r'[a-f0-9]{64}',code_hash):raise HTTPException(400,'Invalid diagram')
        matches=[b for b in row.get('metadata',{}).get('rendered_diagrams',[]) if b.get('code_sha256')==code_hash]
        if not matches:raise HTTPException(404,'Diagram is not bound to this record')
        binding=matches[0];directory='math-rendered-images'
        fields=('sha256','bytes','record_id','source_sha256','raw_sha256','code_sha256')
        if any(any(b.get(k)!=binding.get(k) for k in fields) for b in matches):raise HTTPException(503,'Conflicting diagram bindings')
    if binding is None: raise HTTPException(404, 'Original image is not recovered')
    digest = binding.get('sha256', '')
    if (not re.fullmatch(r'[a-f0-9]{64}', digest) or binding.get('record_id') != identity or
        binding.get('source_sha256') != row['source_sha256'] or binding.get('raw_sha256') != row['raw_sha256']):
        raise HTTPException(503, 'Original image binding is invalid')
    from .content_resources import read_png
    return read_png(root, digest, binding.get('bytes'),
                    legacy_path=folder/directory/(digest+'.png'), legacy_root=folder)



def record(root: Path, identity: str):
    if not re.fullmatch(r'[a-f0-9]{64}',identity): raise HTTPException(400,'Invalid record')
    current=snapshot(root)
    if current is None: raise HTTPException(404,'Stock catalog unavailable')
    conn=sqlite3.connect((current[0]/'catalog.sqlite3').as_uri()+'?mode=ro',uri=True)
    try:
        row=conn.execute('SELECT data_json FROM records WHERE id=?',(identity,)).fetchone()
        if row is None: raise HTTPException(404,'Stock record not found')
        return json.loads(row[0])
    finally: conn.close()
