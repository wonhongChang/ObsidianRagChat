from unittest.mock import Mock

import pytest
from qdrant_client.models import PointStruct


@pytest.fixture
def tag_search(services, monkeypatch):
    from search import notes as note_search
    from search import document_index

    search = Mock()
    monkeypatch.setattr(document_index.es, "search", search)
    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    return note_search.search_relevant_notes, search


def seed(services, search, rows):
    services.store.ensure_collection_exists(3)
    services.qdrant.upsert(
        collection_name=services.store.COLLECTION_NAME,
        points=[
            PointStruct(id=i, vector=[weight, 1.0, 0.0], payload={
                "path": path, "tags": [tag], "hash": body, "chunk_text": body,
            })
            for i, (path, tag, weight, body) in enumerate(rows)
        ],
    )

    def matching_paths(*, query, size, **kwargs):
        # One terms clause matches any requested tag, including legacy mixed-case tags.
        conditions = query.get("bool", {})
        clauses = conditions.get("must", conditions.get("filter", [query]))
        clause, = clauses
        tags = clause["terms"]["tags"]
        hits = [{"_source": {"path": path}} for path, tag, _, _ in rows if tag in tags]
        return {"hits": {"hits": hits[:size], "total": {"value": len(hits), "relation": "eq"}}}

    search.side_effect = matching_paths


@pytest.mark.parametrize("order", ["ABCDEF", "FEDCBA"])
def test_tag_winner_is_independent_of_display_limit_and_es_order(services, tag_search, order):
    retrieve, search = tag_search
    weights = dict(A=4., B=3., C=2., D=1., E=0., F=5.)
    rows = [(f"{name}.md", "backup", weights[name], name) for name in order]
    # Without an actual path filter this unrelated document would win.
    seed(services, search, [*rows, ("excluded.md", "other", 10., "excluded")])

    for k, expected in [(1, ["F.md"]), (2, ["F.md", "A.md"])]:
        hits = retrieve("#Backup recovery", limit=k, filter_tags=["Backup"])
        assert [hit.payload["path"] for hit in hits] == expected
    assert services.embed.call_count == 2


def test_multiple_tags_match_original_and_lowercase_and_deduplicate_copies(services, tag_search):
    retrieve, search = tag_search
    seed(services, search, [
        ("primary.md", "Backup", 5., "same fact"),
        ("copy.md", "backup", 4., "same fact"),
        ("ops.md", "ops", 3., "second fact"),
        ("incident.md", "Ops", 2., "third fact"),
        ("excluded.md", "other", 10., "excluded"),
    ])
    hits = retrieve("#Backup #Ops recovery", limit=3, filter_tags=["Backup", "Ops"])
    assert [hit.payload["path"] for hit in hits] == ["primary.md", "ops.md", "incident.md"]
    assert hits[0].payload["equivalent_paths"] == ["copy.md"]


@pytest.mark.parametrize("failed", [False, True])
def test_empty_or_unavailable_tag_scope_never_embeds_or_searches_globally(
    services, tag_search, monkeypatch, failed,
):
    retrieve, search = tag_search
    vector_search = Mock(side_effect=AssertionError("Tag scope was not resolved"))
    monkeypatch.setattr(services.qdrant, "query_points", vector_search)
    if failed:
        search.side_effect = RuntimeError("ES unavailable")
        with pytest.raises(RuntimeError, match="ES unavailable"):
            retrieve("#Missing recovery", filter_tags=["Missing"])
    else:
        search.return_value = {"hits": {"hits": []}}
        assert retrieve("#Missing recovery", filter_tags=["Missing"]) == []
    services.embed.assert_not_called()
    vector_search.assert_not_called()


def scope_page(start, stop, total):
    paths = [f"folder/{i:05}.md" for i in range(start, stop)]
    return {"hits": {
        "total": {"relation": "eq", "value": total},
        "hits": [{"_source": {"path": path}, "sort": [path]} for path in paths],
    }}


@pytest.mark.parametrize("batch_size,expected_calls", [(1000, 2), (10000, 1)])
def test_later_tag_page_competes_on_global_score(services, tag_search, monkeypatch, batch_size, expected_calls):
    from search import notes as note_search

    monkeypatch.setattr(note_search, "TAG_BATCH_PATHS", batch_size, raising=False)
    retrieve, search = tag_search
    seed(services, search, [
        ("folder/00000.md", "backup", 1., "first"),
        ("folder/01000.md", "backup", 4., "best"),
        ("outside.md", "other", 10., "not eligible"),
    ])

    def page(*, size, search_after=None, **kwargs):
        start = int(search_after[0].split("/")[-1][:-3]) + 1 if search_after else 0
        return scope_page(start, min(start + size, 1001), 1001)

    search.side_effect = page
    lookup = Mock(wraps=services.qdrant.query_points)
    monkeypatch.setattr(services.qdrant, "query_points", lookup)
    hits = retrieve("#backup", limit=2, filter_tags=["backup"])
    assert [p.payload["path"] for p in hits] == ["folder/01000.md", "folder/00000.md"]
    assert search.call_count == 2
    assert lookup.call_count == expected_calls
    services.embed.assert_called_once_with(["#backup"])


def test_tag_batches_bound_encoded_path_bytes(services, monkeypatch):
    from search import notes as note_search

    paths = ["가.md", "a.md", "b.md"]
    monkeypatch.setattr(note_search, "TAG_BATCH_BYTES", 15, raising=False)
    assert list(note_search._path_batches(paths)) == [paths[:1], paths[1:]]


@pytest.mark.parametrize("failure", ["timeout", "shard", "stalled", "error"])
def test_partial_tag_search_must_not_return_a_partial_winner(services, tag_search, failure, monkeypatch):
    from search import notes as note_search

    # The first vector batch already produced a winner when page two fails.
    monkeypatch.setattr(note_search, "TAG_BATCH_PATHS", 500, raising=False)
    retrieve, search = tag_search
    seed(services, search, [("folder/00000.md", "backup", 1., "first")])
    page = scope_page(0, 1000, 3000)
    bad = {
        "timeout": {**page, "timed_out": True},
        "shard": {**page, "_shards": {"failed": 1}},
        "stalled": page,
        "error": RuntimeError("page failed"),
    }
    search.side_effect = [page, bad[failure]]
    with pytest.raises(RuntimeError):
        retrieve("#backup", limit=1, filter_tags=["backup"])
    services.embed.assert_called_once()
