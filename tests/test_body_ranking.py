from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from qdrant_client.models import ScoredPoint

from rag.retrieval import fuse_document_ranks


def body_hit(score, path="a.md", digest="v1"):
    return {"_score": score, "_source": {"path": path, "hash": digest}}


@pytest.mark.parametrize("hits,expected", [
    ([], None),
    ([body_hit(0)], None),
    ([body_hit(float("inf"))], None),
    ([body_hit(20), body_hit(None, "b.md")], None),
    ([body_hit(1)], ("a.md", "v1")),
    ([body_hit(13), body_hit(10, "b.md")], ("a.md", "v1")),
    ([body_hit(12.99), body_hit(10, "b.md")], None),
    ([body_hit(10), body_hit(10, "b.md")], None),
    ([body_hit(20, digest=""), body_hit(10, "b.md")], None),
    ([body_hit(20, path="")], None),
])
def test_only_a_clear_body_leader_is_eligible(services, monkeypatch, hits, expected):
    from search import document_index

    search = Mock(return_value={"hits": {"hits": hits}})
    monkeypatch.setattr(document_index.es, "search", search)
    assert document_index.body_leader("retry interval") == expected
    options = search.call_args.kwargs
    assert options["query"] == {"match": {"text": {"query": "retry interval", "minimum_should_match": 2}}}
    assert options["size"] == 2
    assert options["_source"] == ["path", "hash"]
    assert options["sort"] == [{"_score": "desc"}, {"path": "asc"}]
    assert options["allow_partial_search_results"] is False


@pytest.mark.parametrize("query", ["retry", "RETRY retry?", "検索", "검색 검색", "   "])
def test_single_fragment_skips_body_search(services, monkeypatch, query):
    from search import document_index

    search = Mock(return_value={"hits": {"hits": [body_hit(100)]}})
    monkeypatch.setattr(document_index.es, "search", search)
    assert document_index.body_leader(query) is None
    search.assert_not_called()


@pytest.mark.parametrize("failure", [{"timed_out": True}, {"_shards": {"failed": 1}}])
def test_partial_results_cannot_establish_a_leader(services, monkeypatch, failure):
    from search import document_index

    response = {**failure, "hits": {"hits": [body_hit(100)]}}
    monkeypatch.setattr(document_index.es, "search", Mock(return_value=response))
    with pytest.raises(RuntimeError):
        document_index.body_leader("retry interval")


def points(count=7):
    return [ScoredPoint(id=i, version=1, score=1 - i / 10, payload={
        "path": f"{i}.md", "hash": f"h{i}", "chunk_text": f"Fact {i}.",
    }) for i in range(1, count + 1)]


def test_body_leader_promotes_one_canonical_note_without_changing_scores():
    hits = points(8)
    hits[-1].payload.update(hash="h7", chunk_text="Fact 7.")
    dense = [p.payload["path"] for p in hits]
    baseline = fuse_document_ranks(hits, dense, [], 8)
    result = fuse_document_ranks(hits, dense, [], 8, body_leader=("8.md", "h7"))
    assert [p.id for p in result] == [1, 2, 3, 4, 7, 5, 6]
    assert result[4].payload["equivalent_paths"] == ["8.md"]
    assert result[4].score == baseline[-1].score
    assert result[4].payload["retrieval_score"] == baseline[-1].payload["retrieval_score"]


@pytest.mark.parametrize("leader", [
    ("3.md", "h3"), ("7.md", "old"), ("unknown.md", "h7"), ("title.md", "title"),
])
def test_no_swap_for_top_results_stale_missing_or_title_only_hits(leader):
    hits = points(8)
    dense = [p.payload["path"] for p in hits[:-1]]
    # Keep the title-only hit below fifth place in the fused list.
    hits[-1].payload.update(path="title.md", hash="title")
    titles = [*dense, "title.md"]
    result = fuse_document_ranks(hits, dense, titles, 5, body_leader=leader)
    assert [p.id for p in result] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("mode,limit,count,expected,lookups", [
    ("hybrid", 5, 7, [1, 2, 3, 4, 7], 1),
    ("body_error", 5, 7, [6, 1, 2, 3, 4], 1),
    ("title_error", 5, 7, [1, 2, 3, 4, 5], 0),
    ("hybrid", 4, 7, [1, 2, 3, 4], 0),
    ("hybrid", 5, 5, [1, 2, 3, 4, 5], 0),
    ("tagged", 5, 7, [1, 2, 3, 4, 5], 0),
    ("lexical", 5, 7, [], 0),
])
def test_body_lookup_scope_and_fallback(services, monkeypatch, mode, limit, count, expected, lookups):
    from search import notes as note_search
    from search import document_index

    if mode == "lexical":
        monkeypatch.delenv("OPENAI_EMBEDDING_API_KEY")
    hits = points(count)
    leader = Mock(return_value=("7.md", "h7"))
    titles = Mock(return_value=[])
    if mode == "body_error":
        titles.return_value = [{"path": "6.md", "filename": "retry.md"}]
        leader.side_effect = RuntimeError("ES unavailable")
    if mode == "title_error":
        titles.side_effect = RuntimeError("ES unavailable")
    monkeypatch.setattr(document_index, "body_leader", leader)
    monkeypatch.setattr(document_index, "filename_candidates", titles)
    monkeypatch.setattr(document_index, "tagged_paths", lambda tags: [p.payload["path"] for p in hits])
    monkeypatch.setattr(document_index, "search_lexical_notes", Mock(return_value=[]))
    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    monkeypatch.setattr(services.qdrant, "query_points", Mock(return_value=SimpleNamespace(points=hits)))
    tags = ["ops"] if mode == "tagged" else None
    result = note_search.search_relevant_notes("retry interval", limit=limit, filter_tags=tags)
    assert [p.id for p in result] == expected
    assert leader.call_count == lookups
    assert services.embed.call_count == (0 if mode == "lexical" else 1)
