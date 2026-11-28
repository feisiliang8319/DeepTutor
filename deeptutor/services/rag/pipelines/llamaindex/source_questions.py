"""Keep recognized source question collections within question boundaries.

This transform runs before the sentence splitter. Exact text, the source
document identity and existing metadata survive, including attribution and
file paths. Other documents and pre-embedded nodes pass through.
"""
from __future__ import annotations

import re
from typing import Any, Sequence
from llama_index.core.schema import BaseNode, Document, TransformComponent

COLLECTION = re.compile(r'^# (ScienceQA|QASC|MATH|HARP|HISTORICAL|HISTORICAL-CONTEXT) — [^\n]+\n')
HEADERS = re.compile(r'^## (?P<title>[^\n]+)\n',re.M)
COUNT = re.compile(r'^Problems in this file: (\d+)\s*$',re.M)
FIGURES = re.compile(r'/api/v1/knowledge/(?:scienceqa|math-competition|harp-competition|historical-puzzle-books)/files/figures/[a-f0-9]{64}\.png')
IMAGE_MARKDOWN = re.compile(r'!\[[^\]\n]*\]\('+FIGURES.pattern+r'\)')
AUTHORED_EXPLANATION = re.compile(r'^### Explanation\n+DeepTutor authored explanation; pending educator review\.',re.M)
SOURCE_REVIEW_HOLD = re.compile(r'^### Explanation\n+DeepTutor authored explanation; pending educator review\.\n+SOURCE REVIEW HOLD: ([^\n]+)',re.M)
MATH_SOURCE_REVIEW_HOLD = re.compile(r'^### Solution(?: 1 of [1-9]\d*)?\n+DeepTutor source review — SOURCE REVIEW HOLD: ([^\n]+)',re.M)
MATH_SOLUTION = re.compile(r'^### Solution(?: ([1-9]\d*) of ([1-9]\d*))?\n',re.M)
MATH_SOLUTION_SECTION = 'source_math_solution_1'

def math_solution_segments(text: str) -> list[tuple[str, bool]]:
    """Identify the first retained solution without rewriting any source bytes."""
    headings=list(MATH_SOLUTION.finditer(text))
    if not headings:return [(text,False)]
    first=headings[0]
    if first[1] is not None and first[1]!='1':
        raise ValueError('First source math solution is not numbered 1')
    end=headings[1].start() if len(headings)>1 else len(text)
    result=[]
    if first.start():result.append((text[:first.start()],False))
    result.append((text[first.start():end],True))
    if end<len(text):result.append((text[end:],False))
    return result

def source_review_hold(text: str) -> str | None:
    matches=[*SOURCE_REVIEW_HOLD.finditer(text),*MATH_SOURCE_REVIEW_HOLD.finditer(text)]
    if len(matches)>1:raise ValueError('Ambiguous source review hold')
    return matches[0][1] if matches else None

def authored_explanation_segments(text: str) -> list[str]:
    """Keep a source-labelled authored rationale separate from a long stem.

    The downstream splitter still enforces its size limit. Exact bytes and
    the review notice stay together; this does not certify the explanation.
    """
    matches=list(AUTHORED_EXPLANATION.finditer(text))
    if len(matches)>1:raise ValueError('Ambiguous authored explanation boundary')
    if not matches or matches[0].start()==0:return [text]
    at=matches[0].start()
    return [text[:at],text[at:]]

class SourceQuestionEnricher(TransformComponent):
    @classmethod
    def class_name(cls) -> str:
        return 'SourceQuestionEnricher'

    def __call__(self,nodes:Sequence[BaseNode],**kwargs:Any)->Sequence[BaseNode]:
        result=[]
        for node in nodes:
            result.extend(self._expand(node))
        return result

    def _expand(self,node:BaseNode)->list[BaseNode]:
        if not isinstance(node,Document):return [node]
        text=node.text;collection=COLLECTION.match(text)
        if not collection:return [node]
        headers=list(HEADERS.finditer(text));counts=list(COUNT.finditer(text[:headers[0].start()] if headers else text))
        if len(counts)!=1 or len(headers)!=int(counts[0][1]):
            raise ValueError('Source question count/header mismatch; inspect the source before indexing')
        titles=[h['title'] for h in headers]
        pattern=r'.+ · Q\d+' if collection[1] in {'ScienceQA','QASC'} else r'.+ · Level (?:\d+|\?) · (?:.+ )?Problem \d+'
        if collection[1]=='HISTORICAL':pattern=r'(?:Amusements in Mathematics|The Canterbury Puzzles|A Tangled Tale) · [1-9]\d* · .+'
        if collection[1]=='HISTORICAL-CONTEXT':pattern=r'.+ · Chapter context [1-9]\d* · .+'
        if len(set(titles))!=len(titles) or any(not re.fullmatch(pattern,t) for t in titles):
            raise ValueError('Duplicate or malformed source question title')
        output=[]
        segments=[(text[:headers[0].start()],None)] if headers else [(text,None)]
        segments.extend((text[h.start():headers[i+1].start() if i+1<len(headers) else len(text)],h['title']) for i,h in enumerate(headers))
        figure_urls={title:list(dict.fromkeys(FIGURES.findall(content))) for content,title in segments if title is not None}
        holds={title:source_review_hold(content) for content,title in segments if title is not None}
        withdrawn={title for content,title in segments if collection[1]=='QASC' and title is not None and 'FACT CHECK REQUIRED: The original dataset answer remains unverified.' in content}
        section_segments=[(part,title,is_solution) for content,title in segments
            for part,is_solution in (math_solution_segments(content) if title is not None and collection[1] in {'MATH','HARP'} else [(content,False)])]
        atomic_segments=[]
        for content,title,is_solution in section_segments:
            offset=0
            # The sentence splitter can interpret the dot in .png as a
            # sentence boundary. Give each known source image its own short
            # document while retaining the same question identity and links.
            for image in IMAGE_MARKDOWN.finditer(content):
                if offset<image.start():atomic_segments.append((content[offset:image.start()],title,is_solution))
                atomic_segments.append((image[0],title,is_solution));offset=image.end()
            if offset<len(content):atomic_segments.append((content[offset:],title,is_solution))
        segments=[(part,title,is_solution) for content,title,is_solution in atomic_segments for part in authored_explanation_segments(content)]
        for position,(content,title,is_solution) in enumerate(segments):
            # LlamaIndex keys its document lookup by ID. Separate segments
            # need distinct IDs or the last question overwrites prior metadata.
            copy=node.model_copy(deep=True,update={'id_':f'{node.id_}:question-segment:{position}','embedding':None})
            copy.set_content(content)
            copy.metadata['source_collection_document_id']=node.id_
            if title is None:
                copy.metadata['source_section']='provenance_and_license'
            else:
                copy.metadata['source_context_title' if collection[1]=='HISTORICAL-CONTEXT' else 'source_question_title']=title
                copy.metadata['content_review']='unreviewed_source_reference'
                if is_solution:copy.metadata['source_section']=MATH_SOLUTION_SECTION
                urls=figure_urls.get(title,[])
                if urls:copy.metadata['source_question_figures']='\n'.join(urls)
                if collection[1]=='ScienceQA':copy.metadata['scienceqa_qid']=title.rsplit(' · Q',1)[1]
                if title in withdrawn:copy.metadata['source_inference_status']='withdrawn_pending_review'
                if holds.get(title):copy.metadata['source_review_hold']=holds[title]
            for key in ['source_collection_document_id','source_section','source_question_title','source_context_title','scienceqa_qid','source_question_figures','source_inference_status','content_review','source_review_hold']:
                if key not in copy.excluded_embed_metadata_keys:copy.excluded_embed_metadata_keys.append(key)
                # The retrieval formatter emits these deliberately. Counting
                # every diagram URL in the splitter's metadata budget can
                # leave too little room for even one complete Markdown link.
                if key not in copy.excluded_llm_metadata_keys:copy.excluded_llm_metadata_keys.append(key)
            # Historical illustrations can separate a very short answer from
            # all of its topic words. Retain the book/question identity in
            # embedding input so that answer fragments remain discoverable.
            if collection[1] in {'HISTORICAL','HISTORICAL-CONTEXT'} and title is not None:
                copy.excluded_embed_metadata_keys.remove('source_context_title' if collection[1]=='HISTORICAL-CONTEXT' else 'source_question_title')
            output.append(copy)
        return output
