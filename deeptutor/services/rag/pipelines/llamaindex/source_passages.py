"""Preserve existing newspaper excerpt boundaries and their unreviewed status."""
from __future__ import annotations

from datetime import date
import re
from typing import Any, Sequence
from llama_index.core.schema import BaseNode, Document, TransformComponent

COLLECTION = re.compile(r'^# US Historical Newspapers — Primary Sources, (\d{3}0s)\n')
HEADERS = re.compile(r'^## (?P<date>\d{4}-\d{2}-\d{2}) — passage (?P<number>[1-9]\d*)\n', re.M)
PAGE = re.compile(r'https://chroniclingamerica\.loc\.gov/lccn/(?P<lccn>(?:sn)?(?:\d{8}|\d{10}))/(?P<date>\d{4}-\d{2}-\d{2})/ed-(?P<edition>[1-9]\d*)/seq-(?P<sequence>[1-9]\d*)\.json')


class SourcePassageEnricher(TransformComponent):
    @classmethod
    def class_name(cls) -> str:
        return 'SourcePassageEnricher'

    def __call__(self, nodes: Sequence[BaseNode], **kwargs: Any) -> Sequence[BaseNode]:
        result = []
        for node in nodes:
            result.extend(self._expand(node))
        return result

    def _expand(self, node: BaseNode) -> list[BaseNode]:
        if not isinstance(node, Document) or not COLLECTION.match(node.text):
            return [node]
        text = node.text
        decade = COLLECTION.match(text)[1]
        headers = list(HEADERS.finditer(text))
        preamble = text[:headers[0].start()] if headers else text
        counts = re.findall(r'^Passages in this file: (\d+)\s*$', preamble, re.M)
        all_headers = re.findall(r'^## [^\n]+\n', text, re.M)
        if (len(counts) != 1 or not headers or len(headers) != int(counts[0])
                or len(all_headers) != len(headers)
                or [int(h['number']) for h in headers] != list(range(1, len(headers)+1))):
            raise ValueError('Newspaper passage count or sequence mismatch')
        segments = [(preamble, {'source_section': 'provenance_and_license'})]
        for i, header in enumerate(headers):
            content = text[header.start():headers[i+1].start() if i+1 < len(headers) else len(text)]
            dates = re.findall(r'^\*\*Published:\*\* (\d{4}-\d{2}-\d{2})  \*\*Source page:\*\* (\S+)[ \t]*$', content, re.M)
            if len(dates) != 1:
                raise ValueError('Missing or ambiguous newspaper page identity')
            published, original_url = dates[0]
            page = PAGE.fullmatch(original_url)
            date.fromisoformat(published)
            if (not page or page['date'] != published or published != header['date']
                    or not published.startswith(decade[:3])):
                raise ValueError('Newspaper source date or page URL mismatch')
            segments.append((content, {
                'source_passage_title': f"{decade} · {published} · passage {header['number']}",
                'source_published': published,
                'source_original_page_url': original_url,
                'source_page_url': f"https://www.loc.gov/resource/{page['lccn']}/{published}/ed-{page['edition']}/?sp={page['sequence']}",
            }))
        result = []
        for i, (content, metadata) in enumerate(segments):
            copy = node.model_copy(deep=True, update={'id_':f'{node.id_}:newspaper-passage:{i}', 'embedding':None})
            copy.set_content(content)
            added = {**metadata, 'source_collection_document_id':node.id_, 'content_review':'unreviewed_primary_source_ocr'}
            copy.metadata.update(added)
            for key in added:
                if key not in copy.excluded_embed_metadata_keys:
                    copy.excluded_embed_metadata_keys.append(key)
                if key not in copy.excluded_llm_metadata_keys:
                    copy.excluded_llm_metadata_keys.append(key)
            if 'source_passage_title' in metadata:
                copy.excluded_embed_metadata_keys.remove('source_passage_title')
            result.append(copy)
        return result
