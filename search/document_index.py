from elasticsearch import Elasticsearch, NotFoundError
from dataclasses import dataclass
import math
import os
import re
from dotenv import load_dotenv

load_dotenv()

ES_HOST = os.getenv("ELASTICSEARCH_HOST", "http://localhost:9200")
INDEX_NAME = "obsidian_notes"
METADATA_PAGE_SIZE = 1000
MAX_PATH_WILDCARDS = 64
BODY_LEAD_RATIO = 1.30

# Elasticsearch 클라이언트 생성
es = Elasticsearch([ES_HOST])


@dataclass(frozen=True)
class LexicalHit:
    id: str
    score: float
    payload: dict


def _tag_variants(tags):
    return sorted({variant for tag in tags for variant in (tag, tag.lower()) if variant})


def _metadata_pages(query, fields):
    """The path keyword is also our document ID, so it uniquely orders pages."""
    cursor = None
    seen = 0
    while True:
        response = es.search(
            index=INDEX_NAME, query=query, _source=fields, size=METADATA_PAGE_SIZE,
            sort=[{"path": "asc"}], allow_partial_search_results=False,
            **({"search_after": cursor} if cursor else {}),
        )
        if response.get("timed_out") or response.get("_shards", {}).get("failed"):
            raise RuntimeError("Incomplete Elasticsearch metadata search")
        hits = response["hits"]["hits"]
        total = response["hits"].get("total", {})
        seen += len(hits)
        exact = total.get("relation") == "eq"
        if exact and len(hits) < METADATA_PAGE_SIZE and seen < total["value"]:
            raise RuntimeError("Incomplete Elasticsearch metadata page")
        if not hits:
            return
        if cursor and hits[0]["sort"] <= cursor:
            raise RuntimeError("Elasticsearch metadata cursor did not advance")
        yield [hit["_source"] for hit in hits]
        if len(hits) < METADATA_PAGE_SIZE or (exact and seen >= total["value"]):
            return
        cursor = hits[-1]["sort"]


def tagged_paths(tags):
    query = {"terms": {"tags": _tag_variants(tags)}}
    for page in _metadata_pages(query, ["path"]):
        for doc in page:
            yield doc["path"]


def filename_candidates(terms):
    """Prefilter on the complete path; final title and folder scoring is local."""
    if not terms:
        return
    # A longer CJK term containing a selected bigram adds no candidates.
    anchors = []
    for term in sorted(terms, key=lambda t: (len(t), t)):
        if not any(anchor in term for anchor in anchors):
            anchors.append(term)
        if len(anchors) > MAX_PATH_WILDCARDS:
            break
    # Avoid an unbounded number of wildcard clauses on very long questions.
    query = {"match_all": {}}
    if len(anchors) <= MAX_PATH_WILDCARDS:
        query = {"bool": {"minimum_should_match": 1, "should": [
            {"wildcard": {"path": {"value": f"*{term}*", "case_insensitive": True}}}
            for term in anchors
        ]}}
    for page in _metadata_pages(query, ["path", "filename"]):
        yield from page


def body_leader(query: str) -> tuple[str, str] | None:
    """Nominate one clear body match; titles already vote in document fusion."""
    # ES can simplify a single-term match and bypass minimum_should_match.
    if len(set(re.findall(r"\w+", query.casefold()))) < 2:
        return None
    response = es.search(
        index=INDEX_NAME, query={"match": {"text": {"query": query, "minimum_should_match": 2}}},
        size=2, _source=["path", "hash"], sort=[{"_score": "desc"}, {"path": "asc"}],
        allow_partial_search_results=False,
    )
    if response.get("timed_out") or response.get("_shards", {}).get("failed"):
        raise RuntimeError("Incomplete Elasticsearch body search")
    hits = response["hits"]["hits"]
    if not hits:
        return None
    scores = [float(hit.get("_score") or 0) for hit in hits]
    if not all(math.isfinite(score) and score > 0 for score in scores):
        return None
    if len(scores) > 1 and scores[0] < scores[1] * BODY_LEAD_RATIO:
        return None
    source = hits[0]["_source"]
    if not source.get("path") or not source.get("hash"):
        return None
    return source["path"], source["hash"]


def search_lexical_notes(query: str, limit: int, filter_tags=None):
    """Rank existing ES documents and retain the original matching passages."""
    tags = _tag_variants(filter_tags or [])
    terms = query
    if tags:
        terms = re.sub(r"#\w+|\w+\s*태그", " ", terms).strip()
    if not tags and not terms.strip():
        return []
    conditions = {}
    if tags:
        conditions["filter"] = [{"terms": {"tags": tags}}]
    if terms.strip():
        conditions["must"] = [{"multi_match": {
            "query": terms, "fields": ["filename^3", "text"],
        }}]
    try:
        response = es.search(
            index=INDEX_NAME, query={"bool": conditions}, size=min(limit * 3, 1000),
            source_includes=["path", "filename", "tags", "hash", "text"],
            highlight={
                "pre_tags": [""], "post_tags": [""], "order": "score",
                "fields": {"text": {"fragment_size": 350, "number_of_fragments": 4,
                                    "max_analyzed_offset": 500000}},
            },
            sort=[{"_score": "desc"}, {"path": "asc"}],
        )
    except NotFoundError as exc:
        error = exc.body.get("error") if isinstance(exc.body, dict) else None
        if isinstance(error, dict) and error.get("type") == "index_not_found_exception":
            return []
        raise

    seen = set()
    results = []
    for hit in response["hits"]["hits"]:
        doc = hit["_source"]
        path = doc["path"]
        identity = doc.get("hash") or path
        if identity in seen:
            continue
        body = doc.get("text") or ""
        snippets = list(dict.fromkeys(s.strip() for s in hit.get("highlight", {}).get("text", [])
                                      if s.strip() and s.strip() in body))
        # Filename matches and tag-only lists need a bounded excerpt even without highlights.
        if not snippets:
            snippets = [body[:1600].strip()] if body.strip() else []
        if not snippets:
            continue
        score = float(hit.get("_score") or 0)
        evidence = [{"id": f"{path}:{i}", "text": s, "score": score}
                    for i, s in enumerate(snippets[:4])]
        results.append(LexicalHit(path, score, {
            "path": path, "filename": doc.get("filename") or path,
            "tags": doc.get("tags") or [], "hash": doc.get("hash"),
            "chunk_text": evidence[0]["text"], "retrieved_chunks": evidence,
            "retrieval_method": "lexical",
        }))
        seen.add(identity)
        if len(results) >= limit:
            break
    return results

def get_indexed_documents():
    """Read ES independently so partial sync failures are repaired next time."""
    if not es.indices.exists(index=INDEX_NAME):
        return {}
    from elasticsearch.helpers import scan
    return {
        hit["_source"]["path"]: hit["_source"].get("hash")
        for hit in scan(
            es, index=INDEX_NAME,
            query={"query": {"match_all": {}}, "_source": ["path", "hash"]},
        )
    }

def ensure_index_exists():
    """인덱스가 없으면 생성"""
    if not es.indices.exists(index=INDEX_NAME):
        es.indices.create(
            index=INDEX_NAME,
            body={
                "settings": {
                    "analysis": {
                        "normalizer": {
                            "lowercase_normalizer": {
                                "type": "custom",
                                "filter": ["lowercase"]
                            }
                        }
                    }
                },
                "mappings": {
                    "properties": {
                        "path": {"type": "keyword"},
                        "filename": {"type": "text"},
                        "text": {
                            "type": "text",
                            "analyzer": "standard"
                        },
                        "tags": {
                            "type": "keyword",
                            "normalizer": "lowercase_normalizer"
                        },
                        "mtime": {"type": "date"},
                        "hash": {"type": "keyword"}
                    }
                }
            }
        )
        print(f"✅ Elasticsearch 인덱스 '{INDEX_NAME}' 생성 완료")

def index_document(doc):
    """문서 인덱싱"""
    ensure_index_exists()

    es.index(
        index=INDEX_NAME,
        id=doc["path"],  # path를 고유 ID로 사용
        document={
            "path": doc["path"],
            "filename": doc["filename"],
            "text": doc["text"],
            "tags": doc["tags"],
            "mtime": int(doc["mtime"] * 1000),  # 초 → 밀리초 변환
            "hash": doc["hash"]
        }
    )

def index_documents_bulk(documents):
    """여러 문서를 한번에 인덱싱"""
    ensure_index_exists()

    from elasticsearch.helpers import bulk

    actions = [
        {
            "_index": INDEX_NAME,
            "_id": doc["path"],
            "_source": {
                "path": doc["path"],
                "filename": doc["filename"],
                "text": doc["text"],
                "tags": doc["tags"],
                "mtime": int(doc["mtime"] * 1000),  # 초 → 밀리초 변환
                "hash": doc["hash"]
            }
        }
        for doc in documents
    ]

    success, failed = bulk(es, actions, raise_on_error=False, refresh="wait_for")
    if failed:
        raise RuntimeError(f"Elasticsearch bulk write failed for {len(failed)} documents")
    return success

def delete_document(path):
    """문서 삭제"""
    try:
        es.delete(index=INDEX_NAME, id=path, refresh="wait_for")
        print(f"✅ Elasticsearch에서 '{path}' 삭제 완료")
    except NotFoundError:
        pass
