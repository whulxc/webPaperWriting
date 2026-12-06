"""PaperQA 2026.8.12 manual native pipeline; selected caches never parse PDFs.

This module adds no agent, external metadata, media enrichment, model download,
or budget. Only local evidence retrieval is exposed by this bundled adapter.
"""
# Adapted from the webPaperWriting author's literature-research/paperqa_native.py.
# Uses the separately installed FutureHouse PaperQA package under its own license.
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import socket

os.environ['LITELLM_LOCAL_MODEL_COST_MAP'] = 'True'
PINNED_VERSION = '2026.8.12'
DEFAULT_TOKENIZER_DIR = Path.home() / '.cache/webPaperWriting/paperqa-2026.8.12/tokenizers'
TOKENIZER_URL = 'https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken'
TOKENIZER_NAME = hashlib.sha1(b'https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken').hexdigest()
TOKENIZER_SHA256 = '223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7'


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@contextmanager
def no_network():
    counter = {'attempts': 0}
    def refuse(*args, **kwargs):
        counter['attempts'] += 1
        raise RuntimeError('NETWORK_FORBIDDEN_IN_LOCAL_PREPARATION')
    targets = [(socket, 'create_connection'), (socket, 'getaddrinfo'),
               (socket.socket, 'connect'), (socket.socket, 'connect_ex'), (socket.socket, 'sendto')]
    original = [(obj, name, getattr(obj, name)) for obj, name in targets]
    try:
        for obj, name, _ in original:
            setattr(obj, name, refuse)
        yield counter
    finally:
        for obj, name, function in original:
            setattr(obj, name, function)


class NoLLM:
    def __init__(self):
        self.calls = 0
    async def call_single(self, **kwargs):
        self.calls += 1
        raise RuntimeError('LLM_FORBIDDEN_IN_PREPARATION_OR_SUMMARY')


def native(tokenizer_dir=None):
    if importlib.metadata.version('paper-qa') != PINNED_VERSION or importlib.metadata.version('paper-qa-pypdf') != PINNED_VERSION:
        raise ValueError('PAPERQA_VERSION_MISMATCH')
    root = Path(tokenizer_dir or os.environ.get('TIKTOKEN_CACHE_DIR', DEFAULT_TOKENIZER_DIR))
    if not root.is_absolute() or not (root / TOKENIZER_NAME).is_file() or sha_file(root / TOKENIZER_NAME) != TOKENIZER_SHA256:
        raise ValueError('HASH_VERIFIED_CACHED_TOKENIZER_REQUIRED')
    os.environ['TIKTOKEN_CACHE_DIR'] = str(root)
    from paperqa import Docs, Settings, PQASession
    from paperqa.types import Doc, Text
    from paperqa.llms import NumpyVectorStore
    from lmi import SparseEmbeddingModel
    return Docs, Settings, PQASession, Doc, Text, NumpyVectorStore, SparseEmbeddingModel


def settings_for(count):
    _, Settings, _, _, _, _, _ = native()
    return Settings(llm='gpt-6.1-sol', summary_llm='gpt-6.1-sol',
        parsing={'use_doc_details': False, 'multimodal': False,
                 'reader_config': {'chunk_chars': 2500, 'overlap': 120}},
        answer={'evidence_k': count, 'answer_max_sources': count,
                'evidence_relevance_score_cutoff': 0, 'evidence_skip_summary': True,
                'skip_evidence_citation_strip': True, 'max_concurrent_requests': 1,
                'get_evidence_if_no_contexts': False, 'max_answer_attempts': 1},
        prompts={'pre': None, 'post': None}, verbosity=0)


def validate_sources(manifest, *, require_identity=True, cached=False):
    if not isinstance(manifest, list) or not 1 <= len(manifest) <= 20:
        raise ValueError('ONE_TO_TWENTY_EXPLICIT_SOURCES_REQUIRED')
    seen = set()
    result = []
    for row in manifest:
        path = Path(row['path'])
        if not path.is_absolute() or path.suffix.lower() not in ('.pdf', '.txt', '.html', '.htm'):
            raise ValueError('ABSOLUTE_SUPPORTED_SOURCE_REQUIRED')
        if not path.is_file() or path.stat().st_size > 30 * 1024 * 1024:
            raise ValueError('LOCAL_FILE_MISSING_OR_TOO_LARGE')
        if not row.get('legal_basis') or not row.get('citation'):
            raise ValueError('LEGAL_BASIS_AND_CITATION_REQUIRED')
        actual = sha_file(path)
        if actual in seen:
            raise ValueError('DUPLICATE_SOURCE_NOT_ALLOWED')
        seen.add(actual)
        if require_identity and (not row.get('fulltext_verified') or not (row.get('doi') or row.get('stable_id'))):
            raise ValueError('FULLTEXT_IDENTITY_VERIFICATION_REQUIRED')
        if (require_identity or row.get('sha256')) and row.get('sha256') != actual:
            raise ValueError('FULLTEXT_SHA256_MISSING_OR_CHANGED')
        value = {**row, 'sha256': actual}
        if cached:
            cache = Path(row['page_cache_path'])
            if not cache.is_absolute() or not cache.is_file() or sha_file(cache) != row['page_cache_sha256']:
                raise ValueError('PAGE_CACHE_SHA256_CHANGED')
            if not re.fullmatch(r'[A-Za-z0-9_-]+', row.get('paper_id', '')):
                raise ValueError('PAPER_ID_REQUIRED')
        result.append(value)
    return result


def cached_pages(row):
    data = json.loads(Path(row['page_cache_path']).read_text())
    if row.get('page_cache_shape') == 'R01_array':
        matches = [item for item in data if item['paper_id'] == row['paper_id']]
        if len(matches) != 1:
            raise ValueError('AMBIGUOUS_CACHED_PAPER')
        data = matches[0]
    elif row.get('page_cache_shape') != 'single_object':
        raise ValueError('UNSUPPORTED_PAGE_CACHE_SCHEMA')
    if data['paper_id'] != row['paper_id'] or data['source_sha256'] != row['sha256']:
        raise ValueError('PAGE_CACHE_SOURCE_IDENTITY_CHANGED')
    pages = data['pages']
    if not pages or any(type(p.get('pdf_page')) is not int or not isinstance(p.get('text'), str) for p in pages):
        raise ValueError('CACHED_PDF_PAGE_MAPPING_REQUIRED')
    if len({p['pdf_page'] for p in pages}) != len(pages):
        raise ValueError('DUPLICATE_CACHED_PAGE')
    return pages


def restore_docs(path):
    Docs, _, _, _, Text, Store, _ = native()
    data = json.loads(Path(path).read_text())
    if 'texts' in data['texts_index']:
        data['texts_index']['texts'] = [Text.model_validate(item) for item in data['texts_index']['texts']]
    data['texts_index'] = Store.model_validate(data['texts_index'])
    return Docs.model_validate(data)


def artifact_directory(path):
    root = Path(path)
    if not root.is_absolute():
        raise ValueError('ABSOLUTE_PAYLOAD_DIRECTORY_REQUIRED')
    root = root.resolve()
    text = root.as_posix() + '/'
    if '/.agents/skills/' in text or '/shared-skills/' in text or '/codex-home/skills/' in text or '/codex-runtime/' in text:
        raise ValueError('PROJECT_ARTIFACT_PATH_FORBIDDEN')
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_new(path, data):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def canonical_context_order(session):
    # Native aget_evidence deduplicates via a Python set. Its iteration order is
    # process-dependent even though the retrieved chunks, IDs and scores agree.
    # Canonicalize order only; never change membership, relevance or embeddings.
    session.contexts.sort(key=lambda context: (str(context.text.doc.dockey),
        context.text.name, context.id))
    return session


def pointers(session, sources):
    lookup = {row['sha256']: row for row in sources}
    result = []
    for context in session.contexts:
        text = context.text
        row = lookup[str(text.doc.dockey)]
        match = re.fullmatch(r'(.+) PDF page (\d+) chunk (\d+)', text.name)
        result.append({'source': row, 'paper_id': row.get('paper_id'), 'doi': row.get('doi'),
            'location': text.name, 'pdf_page': int(match[2]) if match else None,
            'chunk': int(match[3]) if match else None,
            'chunk_sha256': hashlib.sha256(text.text.encode()).hexdigest(),
            'verbatim_excerpt': text.text, 'score': context.score,
            'support_status': 'retrieved_requires_human_verification'})
    return result


@dataclass
class PreparedQuery:
    docs: object
    session: object
    settings: object
    embedding: object
    no_llm: NoLLM
    sources: list
    provenance: dict

    def receipt(self):
        return {**self.provenance, 'question': self.session.question,
                'evidence': pointers(self.session, self.sources),
                'scientific_support_verified': False}


async def prepare_cached_query(manifest, question, *, selected_pages=None, evidence_k=None,
                               embedding_dim=4096, payload_dir=None, tokenizer_dir=None):
    """Build/reload native Docs+Session from hash-bound cached page text only.

    selected_pages maps paper_id to explicit PDF page numbers. When supplied,
    omitted papers are identity-checked but not ingested. evidence_k=None keeps
    all selected chunks; this is a controlled evidence package, not a test of
    unrestricted full-document recall. Returned PreparedQuery exposes native
    docs/session/settings/embedding/no_llm plus JSON-safe receipt().
    """
    with no_network() as network:
        Docs, _, Session, Doc, Text, _, Embedding = native(tokenizer_dir)
        sources = validate_sources(manifest, cached=True)
        if not isinstance(question, str) or not question.strip():
            raise ValueError('QUESTION_REQUIRED')
        if selected_pages is not None:
            ids = {row['paper_id'] for row in sources}
            if not selected_pages or set(selected_pages) - ids:
                raise ValueError('SELECTED_PAGE_PAPER_UNKNOWN')
            for pages in selected_pages.values():
                if not pages or any(type(page) is not int or page < 1 for page in pages):
                    raise ValueError('INVALID_SELECTED_PAGES')
        identity = {'version': PINNED_VERSION, 'sources': sources, 'selected_pages': selected_pages,
                    'embedding_dim': embedding_dim, 'question': question, 'evidence_k': evidence_k}
        key = digest(identity)
        root = artifact_directory(payload_dir) if payload_dir is not None else None
        index = root / (key + '-docs.json') if root else None
        binding = root / (key + '-binding.json') if root else None
        ingestion = []
        if index is not None and index.exists():
            bound = json.loads(binding.read_text())
            if bound['identity_sha256'] != key or bound['index_sha256'] != sha_file(index):
                raise ValueError('CACHED_NATIVE_INDEX_BINDING_CHANGED')
            docs = restore_docs(index)
            ingestion = bound['ingestion']
            mode = 'reloaded_native_2026_index'
        else:
            docs = Docs()
            for row in sources:
                if selected_pages is not None and row['paper_id'] not in selected_pages:
                    continue
                pages = cached_pages(row)
                if selected_pages is not None:
                    requested = set(selected_pages[row['paper_id']])
                    if requested - {page['pdf_page'] for page in pages}:
                        raise ValueError('SELECTED_PAGE_NOT_IN_CACHE')
                    pages = [page for page in pages if page['pdf_page'] in requested]
                doc = Doc(docname=row['paper_id'], dockey=row['sha256'], citation=row['citation'])
                texts = []
                for page in pages:
                    for start in range(0, len(page['text']), 2380):
                        content = page['text'][start:start+2500]
                        if content.strip():
                            texts.append(Text(text=content, name=f"{row['paper_id']} PDF page {page['pdf_page']} chunk {start//2380+1}", doc=doc))
                if not texts:
                    raise ValueError('SELECTED_CACHE_HAS_NO_TEXT')
                await docs.aadd_texts(texts, doc, settings=settings_for(1), embedding_model=Embedding(ndim=embedding_dim))
                ingestion.append({'paper_id': row['paper_id'], 'pdf_pages': [p['pdf_page'] for p in pages], 'chunks': len(texts)})
            if root:
                save_new(index, json.loads(docs.model_dump_json()))
                save_new(binding, {'identity_sha256': key, 'index_sha256': sha_file(index), 'ingestion': ingestion})
                docs = restore_docs(index)
            mode = 'converted_existing_page_text_to_native_2026_schema'
        count = len(docs.texts) if evidence_k is None else evidence_k
        if type(count) is not int or count < 1:
            raise ValueError('POSITIVE_EVIDENCE_K_REQUIRED')
        settings = settings_for(count)
        guard = NoLLM(); embedding = Embedding(ndim=embedding_dim)
        session = await docs.aget_evidence(Session(question=question, config_md5=settings.md5), settings=settings,
            embedding_model=embedding, summary_llm_model=guard)
        if not session.contexts or guard.calls:
            raise ValueError('NO_CANDIDATE_CONTEXT_OR_UNEXPECTED_LLM')
        canonical_context_order(session)
        # Skip-summary native contexts strip boundary whitespace. Restore
        # the same retrieved Text bytes; no new evidence or generated summary.
        for context in session.contexts:
            context.context = context.text.text
        # answer_max_sources counts chunks, not papers. Keep the full retrieved
        # set and check the serializer, so live cannot silently drop passages.
        context_string = await settings.context_serializer(contexts=session.contexts, question=question, pre_str=None)
        if any(context.text.text not in context_string for context in session.contexts):
            raise ValueError('ANSWER_PROMPT_DROPPED_SELECTED_CONTEXT')
        session_path = root / (key + '-retrieval-session.json') if root else None
        if session_path:
            if session_path.exists():
                previous = canonical_context_order(Session.model_validate(json.loads(session_path.read_text())))
                if (pointers(previous, sources) != pointers(session, sources)
                        or previous.question != question or previous.config_md5 != settings.md5
                        or previous.answer or previous.raw_answer
                        or [c.id for c in previous.contexts] != [c.id for c in session.contexts]):
                    raise ValueError('CACHED_NATIVE_SESSION_CONTEXT_CHANGED')
                # Context.model_validate strips boundary whitespace again.
                # Restore only the same cached native Text, as on fresh retrieval.
                for context in previous.contexts:
                    context.context = context.text.text
                session = previous
            else:
                save_new(session_path, json.loads(session.model_dump_json()))
        validate_sources(manifest, cached=True)
        return PreparedQuery(docs, session, settings, embedding, guard, sources,
            {'schema': 'literature-research.native-cache-query.v2', 'paperqa_version': PINNED_VERSION,
             'index_mode': mode, 'pdf_parse_calls': 0, 'ingestion': ingestion,
             'retrieval_scope': 'human_selected_method_pages' if selected_pages is not None else 'selected_cached_documents',
             'selected_pages': selected_pages, 'embedding': 'local_sparse', 'embedding_dim': embedding_dim,
             'index_path': str(index) if index else None, 'index_sha256': sha_file(index) if index else None,
             'retrieval_session_path': str(session_path) if session_path else None,
             'retrieval_session_sha256': sha_file(session_path) if session_path else None,
             'all_retrieved_contexts_enter_answer_prompt': True, 'retrieved_chunks': len(session.contexts),
             'context_order': 'source_sha256_then_location_then_native_context_id',
             'verbatim_contexts_restored_from_same_native_text': True,
             'llm_calls_during_preparation': guard.calls, 'blocked_network_attempts': network['attempts'],
             'external_metadata_enrichment': False, 'media_enrichment': False, 'agent_enabled': False})


