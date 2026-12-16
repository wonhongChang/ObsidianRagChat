"""Run keyword or hybrid retrieval using the ranking rules in rag.retrieval and rag.comparison."""
import json
import logging
from collections import defaultdict

from embed.embedder import embed_texts
from rag.comparison import complementary_note, folder_subjects, is_comparison, split_winner, tagged_complement
from rag.retrieval import (
    BODY_SLOT, MAX_CHUNKS_PER_DOCUMENT, add_structured_evidence, collect_evidence, filename_keywords, fuse_document_ranks,
    is_preamble_hit, rank_title_paths, supplement_evidence,
)

logger = logging.getLogger(__name__)
TAG_BATCH_PATHS = 10000
TAG_BATCH_BYTES = 512 * 1024


def _path_filter(paths):
    from qdrant_client.models import FieldCondition, Filter, MatchAny

    return Filter(must=[FieldCondition(key="path", match=MatchAny(any=paths))])


def _path_batches(paths):
    """Coalesce ES pages without building an unbounded Qdrant filter."""
    batch = []
    size = 0
    for path in paths:
        encoded_size = len(json.dumps(path, ensure_ascii=False).encode("utf-8")) + 1
        if batch and (len(batch) >= TAG_BATCH_PATHS or size + encoded_size > TAG_BATCH_BYTES):
            yield batch
            batch = []
            size = 0
        batch.append(path)
        size += encoded_size
    if batch:
        yield batch


def _dense_chunks(client, collection, vector, chunk_limit, paths=None):
    options = dict(collection_name=collection, query=vector)
    if paths is not None:
        options["query_filter"] = _path_filter(paths)
    # A small oversample usually absorbs old tag-only chunks in one request.
    fetch = chunk_limit + 10
    passages = []
    seen = set()
    while len(passages) < chunk_limit:
        hits = client.query_points(**options, limit=fetch).points
        if hits and all(hit.id in seen for hit in hits):
            raise RuntimeError("Vector search page did not advance")
        for hit in hits:
            if hit.id not in seen and not is_preamble_hit(hit):
                passages.append(hit)
            seen.add(hit.id)
        if len(hits) < fetch:
            break
        options["offset"] = options.get("offset", 0) + fetch
    return passages[:chunk_limit]


def _tagged_chunks(client, collection, query, tags, chunk_limit):
    from search.document_index import tagged_paths

    # No matching scope means no embedding call. Never turn a failed or empty
    # filter into a global search, even if an earlier page produced hits.
    vector = None
    best = []
    for paths in _path_batches(tagged_paths(tags)):
        if vector is None:
            vector = embed_texts([query])[0]
        hits = _dense_chunks(client, collection, vector, chunk_limit, paths)
        best.extend(hits)
        best.sort(key=lambda p: (-p.score, p.payload["path"], str(p.id)))
        del best[chunk_limit:]
    return best, vector


def _path_chunks(client, collection, vector, paths, *, evidence_only=False):
    options = dict(collection_name=collection, query=vector, query_filter=_path_filter(paths))
    if evidence_only:
        # The selected note already carries its metadata and surrounding text.
        options["with_payload"] = [
            "path", "hash", "chunk_version", "chunk_index", "chunk_count", "chunk_text", "section",
        ]
    # Leave room for a metadata-only first chunk in older indexes.
    size = MAX_CHUNKS_PER_DOCUMENT + 1
    if len(paths) == 1:
        hits = client.query_points(**options, limit=size).points
    else:
        groups = client.query_points_groups(
            **options, group_by="path", limit=len(paths), group_size=size,
        ).groups
        hits = (hit for group in groups for hit in group.hits)
    return [hit for hit in hits if not is_preamble_hit(hit)]


def _refill_evidence(client, collection, vector, documents, dense_paths):
    """Recover matches below the global cutoff without changing document ranks."""
    paths = []
    for doc in documents:
        p = doc.payload
        expected = min(p.get("chunk_count") or MAX_CHUNKS_PER_DOCUMENT, MAX_CHUNKS_PER_DOCUMENT)
        if p.get("path") in dense_paths and len(p["retrieved_chunks"]) < expected:
            paths.append(p["path"])
    if not paths:
        return documents
    try:
        extra = defaultdict(list)
        for hit in _path_chunks(client, collection, vector, paths, evidence_only=True):
            extra[hit.payload["path"]].append(hit)
    except Exception as exc:
        logger.warning("Evidence refill unavailable (%s)", type(exc).__name__)
        return documents
    for doc in documents:
        path = doc.payload.get("path")
        if path in paths and path in extra:
            doc.payload["retrieved_chunks"] = collect_evidence(
                doc, extra[path], doc.payload["retrieved_chunks"],
            )
    return documents


def _comparison_candidate(query, selected, remaining, dense_paths, client, collection):
    from qdrant_client.models import QueryRequest

    candidate = complementary_note(query, selected, remaining, dense_paths)
    if candidate is not None:
        return candidate
    split = folder_subjects(query, selected, remaining)
    if not split:
        return None
    subjects, scoped = split
    try:
        # Only the two substrings of the user's query are embedded, never note content.
        vectors = embed_texts(subjects, timeout=5)
        if len(vectors) != 2 or not all(vectors):
            return None
        scope = _path_filter(list(scoped))
        responses = client.query_batch_points(collection_name=collection, timeout=5, requests=[
            QueryRequest(query=v, filter=scope, limit=5, with_payload=[
                "path", "hash", "chunk_version", "chunk_text", "chunk_index", "chunk_count",
            ]) for v in vectors
        ])
        return split_winner(responses, selected, scoped)
    except Exception as exc:
        logger.warning("Comparison search unavailable (%s)", type(exc).__name__)
        return None


def search_relevant_notes(query: str, limit: int = 5, filter_tags: list = None):
    """Rank matching notes, retaining supporting chunks until document fusion."""
    from rag.model_config import retrieval_mode
    from search.document_index import search_lexical_notes

    if retrieval_mode() == "lexical":
        return search_lexical_notes(query, limit=limit, filter_tags=filter_tags)

    from embed.vector_store import client, COLLECTION_NAME

    chunk_limit = min(max(limit * 10, 50), 500)
    if filter_tags:
        results, vector = _tagged_chunks(client, COLLECTION_NAME, query, filter_tags, chunk_limit)
    else:
        vector = embed_texts([query])[0]
        results = _dense_chunks(client, COLLECTION_NAME, vector, chunk_limit)

    if not results:
        return []

    at_cutoff = len(results) == chunk_limit
    dense_hits = results
    dense_paths = list(dict.fromkeys(r.payload.get("path", str(r.id)) for r in results))
    title_paths = []
    leader = None
    compare = bool(filter_tags and limit >= BODY_SLOT and len(dense_paths) > limit and is_comparison(query))
    if not filter_tags:
        from search.document_index import body_leader, filename_candidates

        terms = filename_keywords(query)
        try:
            title_paths = rank_title_paths(terms, filename_candidates(terms), dense_paths, results)
            dense_set = set(dense_paths)
            extra = [path for path in title_paths if path not in dense_set]
            if extra:
                results = list(results) + _path_chunks(client, COLLECTION_NAME, vector, extra)
        except Exception as exc:
            # An incomplete title ranking must not bias otherwise valid dense hits.
            title_paths = []
            logger.warning("Filename ranking unavailable (%s)", type(exc).__name__)
        else:
            if limit >= BODY_SLOT and len(dense_paths) > BODY_SLOT:
                try:
                    leader = body_leader(query)
                    compare = leader is None and is_comparison(query)
                except Exception as exc:
                    logger.warning("Body ranking unavailable (%s)", type(exc).__name__)

    ranked = fuse_document_ranks(
        results, dense_paths, title_paths, len(results) if compare else limit, body_leader=leader,
    )
    documents = ranked[:limit]
    supplement_evidence(query, documents, dense_hits)
    if compare and len(ranked) > limit and not documents[-1].payload.get("supplement"):
        if filter_tags:
            candidate = tagged_complement(query, documents, ranked[limit:])
        else:
            candidate = _comparison_candidate(
                query, documents, ranked[limit:], set(dense_paths), client, COLLECTION_NAME,
            )
        if candidate is not None:
            documents[-1] = candidate
    if at_cutoff:
        _refill_evidence(client, COLLECTION_NAME, vector, documents, set(dense_paths))
    add_structured_evidence(query, documents, dense_hits)
    return documents
