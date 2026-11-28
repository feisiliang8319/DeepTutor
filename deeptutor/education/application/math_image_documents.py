"""Retain source-bound math figure links across later reasoning corrections."""
import re
import hashlib

def sha(blob):return hashlib.sha256(blob.encode() if isinstance(blob,str) else blob).hexdigest()

def append_figures(block,bindings,library):
    if '<!-- deeptutor:source-figure ' in block:raise ValueError('Figure references already present')
    headings=list(re.finditer(r'^### ([^\n]+)\n',block,re.M));ranges={}
    for i,h in enumerate(headings):
        if h[1]=='Problem':ranges['prompt']=(h.end(),headings[i+1].start() if i+1<len(headings) else len(block))
        if h[1].startswith('Solution') and 'explanation' not in ranges:ranges['explanation']=(h.end(),len(block))
    replacements=[];accepted=[];held=[]
    for binding in bindings:
        field=binding['field'];ordinal=binding['ordinal']
        if field not in ranges:held.append({**binding,'reason':'current_field_missing'});continue
        begin,end=ranges[field];matches=list(re.finditer(r'\[asy\](.*?)\[/asy\]',block[begin:end],re.S|re.I))
        if ordinal>=len(matches) or sha(matches[ordinal][1])!=binding['code_sha256']:
            held.append({**binding,'reason':'current_code_binding_changed'});continue
        m=matches[ordinal]
        if '//' in m[1]:raise ValueError('Unverified line-comment layout')
        url=f"/api/v1/knowledge/{library}/files/figures/{binding['sha256']}.png"
        insertion=(f"\n\n<!-- deeptutor:source-figure {binding['code_sha256']} -->\n"
          '> Source drawing rendered from the retained code. Visual and teaching review remain pending; this image does not approve the answer.\n\n'
          f"![Source {field} diagram {ordinal+1}]({url})\n<!-- /deeptutor:source-figure -->\n\n")
        replacements.append((begin+m.end(),insertion));accepted.append({**binding,'url':url})
    if len({offset for offset,_ in replacements})!=len(replacements):raise ValueError('Duplicate figure location')
    result=block
    for offset,insertion in sorted(replacements,reverse=True):result=result[:offset]+insertion+result[offset:]
    restored=re.sub(r'\n\n<!-- deeptutor:source-figure [a-f0-9]{64} -->\n.*?<!-- /deeptutor:source-figure -->\n\n','',result,flags=re.S)
    if restored!=block:raise ValueError('Original bytes changed')
    return result,accepted,held


def strip_image_document(text):
    pattern=r'\n\n<!-- deeptutor:source-figure [a-f0-9]{64} -->\n.*?<!-- /deeptutor:source-figure -->\n\n'
    matches=list(re.finditer(pattern,text,re.S))
    if text.count('<!-- deeptutor:source-figure ')!=len(matches) or text.count('<!-- /deeptutor:source-figure -->')!=len(matches):
        raise ValueError('Malformed math image marker')
    return re.sub(pattern,'',text,flags=re.S)


def restore_image_document(text,rows):
    headers=list(re.finditer(r'^## ([^\n]+)\n',text,re.M))
    locations={h[1]:(h.start(),headers[i+1].start() if i+1<len(headers) else len(text)) for i,h in enumerate(headers)}
    if len(locations)!=len(headers):raise ValueError('Duplicate source question title')
    replacements=[]
    for row in rows:
        entries=row.get('metadata',{}).get('rendered_diagrams',[])
        if not entries:continue
        if row['title'] not in locations:raise ValueError('Bound math question missing')
        for entry in entries:
            if any(entry[k]!=row[k] for k in ['source_sha256','raw_sha256']) or entry['record_id']!=row['id']:
                raise ValueError('Math image source binding mismatch')
        start,end=locations[row['title']]
        patched,accepted,held=append_figures(text[start:end],entries,row['library'])
        if held or len(accepted)!=len(entries):raise ValueError('Math drawing changed; review image binding before publishing')
        replacements.append((start,end,patched))
    output=text
    for start,end,patched in sorted(replacements,reverse=True):output=output[:start]+patched+output[end:]
    return output
