import pytest
from llama_index.core import Document
from llama_index.core.schema import TextNode
from llama_index.core.node_parser import SentenceSplitter
from deeptutor.services.rag.pipelines.llamaindex.source_questions import SourceQuestionEnricher

URL='/api/v1/knowledge/scienceqa/files/figures/'+'a'*64+'.png'
TEXT=f'# ScienceQA — sample\nProblems in this file: 2\nLicense retained.\n\n## biology · grade3 · Q7\nQuestion one.\n![figure]({URL})\nAnswer one.\n\n## biology · grade3 · Q8\nQuestion two. Answer two.\n'

def test_exact_text_source_identity_and_exclusions_survive():
    original=Document(id_='source-file',text=TEXT,metadata={'file_path':'example.md','license':'retained'},excluded_embed_metadata_keys=['file_path'],excluded_llm_metadata_keys=['file_path'])
    result=SourceQuestionEnricher()([original])
    assert ''.join(x.text for x in result)==TEXT
    assert len(result)==5
    assert len({x.id_ for x in result})==5
    assert all(x.metadata['source_collection_document_id']=='source-file' and x.metadata['license']=='retained' for x in result)
    assert all('file_path' in x.excluded_embed_metadata_keys and 'file_path' in x.excluded_llm_metadata_keys for x in result)
    assert original.metadata=={'file_path':'example.md','license':'retained'}

def test_sentence_splitter_never_joins_questions_and_links_stay_bound():
    documents=SourceQuestionEnricher()([Document(text=TEXT)])
    nodes=SentenceSplitter(chunk_size=512,chunk_overlap=20).get_nodes_from_documents(documents)
    one=[n for n in nodes if n.metadata.get('scienceqa_qid')=='7']
    two=[n for n in nodes if n.metadata.get('scienceqa_qid')=='8']
    assert one and two
    assert all('Q8' not in n.text and n.metadata['source_question_figures']==URL for n in one)
    assert all('source_question_figures' in n.excluded_llm_metadata_keys for n in one)
    assert all('Q7' not in n.text and 'source_question_figures' not in n.metadata for n in two)

@pytest.mark.parametrize('corpus,title',[('MATH','Algebra · Level 3 · Problem 1'),('MATH','Geometry · Level ? · Problem 259'),('HARP','Geometry · Level 5 · AIME_I 2000 Problem 3')])
def test_math_and_harp(corpus,title):
    result=SourceQuestionEnricher()([Document(text=f'# {corpus} — sample\nProblems in this file: 1\n## {title}\nAnswer.\n')])
    assert result[1].metadata['source_question_title']==title

@pytest.mark.parametrize('text',[TEXT.replace('file: 2','file: 3'),TEXT.replace('Q8','Q7'),TEXT.replace('## biology · grade3 · Q8','## Unrelated heading')])
def test_malformed_recognized_source_fails_observably(text):
    with pytest.raises(ValueError):SourceQuestionEnricher()([Document(text=text)])

def test_unrelated_documents_and_embedded_nodes_are_unchanged():
    nodes=[Document(text='# Other collection\n## Chapter one\n'),TextNode(text=TEXT,embedding=[.1,.2])]
    result=SourceQuestionEnricher()(nodes)
    assert all(a is b for a,b in zip(nodes,result))

def test_markdown_image_survives_every_nearby_chunk_boundary():
    for length in range(50,160,5):
        text='# ScienceQA — sample\nProblems in this file: 1\n## biology · grade3 · Q7\n'+('geometry '*length)+f'![figure]({URL})\nSolution evidence.\n'
        documents=SourceQuestionEnricher()([Document(text=text)])
        assert ''.join(d.text for d in documents)==text
        nodes=SentenceSplitter(chunk_size=128,chunk_overlap=0).get_nodes_from_documents(documents)
        assert any(f'![figure]({URL})' in n.text for n in nodes)
        assert all(n.metadata['source_question_figures']==URL for n in nodes if n.metadata.get('scienceqa_qid')=='7')
