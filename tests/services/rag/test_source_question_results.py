from llama_index.core.schema import NodeWithScore,TextNode
from deeptutor.services.rag.pipelines.llamaindex.pipeline import LlamaIndexPipeline

URL='/api/v1/knowledge/math-competition/files/figures/'+'a'*64+'.png'

def result(meta):
    pipeline=object.__new__(LlamaIndexPipeline)
    return pipeline._nodes_to_result('query',[NodeWithScore(node=TextNode(text='A solution-only chunk.',metadata=meta),score=.7)])

def test_solution_chunk_retains_its_own_question_figure_and_pending_status():
    r=result({'file_name':'math-geometry.md','source_question_title':'Geometry · Level 2 · Problem 1','content_review':'unreviewed_source_reference','source_question_figures':URL})
    assert 'Question: Geometry · Level 2 · Problem 1' in r['content']
    assert 'question and answer review pending' in r['content']
    assert 'not been visually inspected' in r['content'] and URL in r['content']
    assert r['sources'][0]['figure_urls']==[URL]
    assert r['sources'][0]['content_status']=='unreviewed_source_reference'

def test_unrelated_or_unsafe_figure_urls_are_not_returned():
    r=result({'source_question_title':'Question','content_review':'unreviewed_source_reference','source_question_figures':'https://unrelated.test/a.png\n/api/v1/knowledge/private/files/../../secret'})
    assert r['sources'][0]['figure_urls']==[] and 'unrelated.test' not in r['content']

def test_existing_scienceqa_index_metadata_is_supported():
    url=URL.replace('math-competition','scienceqa')
    r=result({'scienceqa_qid':'253','original_image_url':url,'content_review':'unreviewed_source_reference'})
    assert r['sources'][0]['question_title']=='ScienceQA Q253'
    assert r['sources'][0]['figure_urls']==[url]

def test_ordinary_retrieval_does_not_gain_source_question_markers():
    r=result({'file_name':'normal.md'})
    assert r['content']=='A solution-only chunk.' and 'question_title' not in r['sources'][0]
