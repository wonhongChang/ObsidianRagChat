"""Search-level checks for evidence recovered after note selection."""
from math import hypot
from unittest.mock import Mock

import pytest
from qdrant_client.models import PointStruct

from rag.context import note_context


# A has six hits in the first 50. B and C have just three each; a long,
# lower-ranked file occupies the remaining slots ahead of their next facts.
RANKS = {
    "a.md": (1, 4, 7, 10, 11, 12),
    "b.md": (2, 5, 8, 51, 53, 55),
    "c.md": (3, 6, 9, 52, 54, 56),
}


@pytest.fixture
def retrieve(services, monkeypatch):
    from search import notes as note_search
    from search import document_index

    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    monkeypatch.setattr(document_index.es, "search", Mock(return_value={"hits": {"hits": []}}))
    services.store.ensure_collection_exists(3)

    def search(tagged=False):
        eligible = {**RANKS, "long.md": range(13, 51)}
        files = dict(eligible)
        if tagged:
            files["outside.md"] = (0,)
            monkeypatch.setattr(document_index, "tagged_paths", lambda tags: iter(eligible))
        services.qdrant.upsert(collection_name=services.store.COLLECTION_NAME, points=[
            PointStruct(id=i, vector=[100. - i, 50., 0.], payload={
                "path": path, "filename": path, "hash": path, "chunk_count": len(ranks),
                "chunk_text": f"Fact {i}.", "chunk_version": 2,
            })
            for path, ranks in files.items() for i in ranks
        ])
        query = "#ops retention" if tagged else "retention"
        hits = note_search.search_relevant_notes(query, limit=3, filter_tags=["ops"] if tagged else None)
        services.embed.assert_called_once_with([query])
        assert [hit.payload["path"] for hit in hits] == list(RANKS)
        for rank, hit in enumerate(hits, 1):
            assert hit.id == rank
            assert hit.score == pytest.approx((100 - rank) / hypot(100 - rank, 50))
            assert hit.payload["retrieval_score"] == pytest.approx(1 / (60 + rank))
        return hits

    return search


@pytest.mark.parametrize("tagged", [False, True])
@pytest.mark.parametrize("index", [0, 1], ids=["fifth-in-note", "below-global-cutoff"])
def test_selected_notes_recover_fifth_and_below_cutoff_facts(retrieve, tagged, index):
    hits = retrieve(tagged)
    hit = hits[index]
    expected = [f"Fact {i}." for i in RANKS[hit.payload["path"]][:5]]
    assert [e["text"] for e in hit.payload["retrieved_chunks"]] == expected
    assert all(text in note_context(hit.payload) for text in expected)


def test_refill_failure_preserves_original_hits(retrieve, services, monkeypatch):
    failure = Mock(side_effect=RuntimeError("group lookup unavailable"))
    monkeypatch.setattr(services.qdrant, "query_points_groups", failure)
    _, second, third = retrieve()
    failure.assert_called_once()
    fields = failure.call_args.kwargs["with_payload"]
    assert {"hash", "chunk_version", "chunk_text", "path"}.issubset(fields)
    assert "parent_text" not in fields
    assert_initial_evidence(second, third)


def test_refill_never_mixes_new_document_or_chunk_versions(retrieve, services, monkeypatch):
    grouped = services.qdrant.query_points_groups
    refreshed = []

    def replace_before_lookup(*args, **kwargs):
        for path, change in (("b.md", {"hash": "changed"}), ("c.md", {"chunk_version": 3})):
            services.qdrant.set_payload(
                collection_name=services.store.COLLECTION_NAME, points=list(RANKS[path]),
                payload={**change, "chunk_text": "A newer revision."},
            )
        response = grouped(*args, **kwargs)
        refreshed.extend(group.id for group in response.groups)
        return response

    monkeypatch.setattr(services.qdrant, "query_points_groups", replace_before_lookup)
    _, second, third = retrieve()
    assert {"b.md", "c.md"} <= set(refreshed)
    assert_initial_evidence(second, third)


def assert_initial_evidence(second, third):
    for hit in (second, third):
        assert [e["text"] for e in hit.payload["retrieved_chunks"]] == [
            f"Fact {i}." for i in RANKS[hit.payload["path"]] if i <= 50
        ]


@pytest.mark.parametrize("tagged", [False, True])
@pytest.mark.parametrize("size", [8, 60])
def test_supplement_reuses_dense_hits_without_another_lookup(services, monkeypatch, tagged, size):
    from search import notes as note_search
    from search import document_index

    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    monkeypatch.setattr(document_index, "tagged_paths", lambda tags: iter(["guide.md"]))
    monkeypatch.setattr(document_index, "filename_candidates", lambda terms: iter(()))
    services.store.ensure_collection_exists(3)
    question = "archive retention"
    detail = "Archive retention: exceptions expire in June."
    services.qdrant.upsert(collection_name=services.store.COLLECTION_NAME, points=[
        PointStruct(id=i, vector=[100. - i, 50., 0.], payload={
            "path": "guide.md", "filename": "guide.md", "hash": "v1", "chunk_version": 3,
            "chunk_count": size, "chunk_index": i, "section": question if i == 7 else "",
            "chunk_text": detail if i == 7 else f"Fact {i}.",
        }) for i in range(size)
    ])
    lookup = Mock(wraps=services.qdrant.query_points)
    monkeypatch.setattr(services.qdrant, "query_points", lookup)
    docs = note_search.search_relevant_notes(question, limit=1, filter_tags=["ops"] if tagged else None)
    services.embed.assert_called_once_with([question])
    lookup.assert_called_once()
    from rag.generator import _prepare_context
    context, sources, _ = _prepare_context(docs, 1, False)
    assert len(sources) == 1 and sources[0]["filename"] == "guide.md"
    assert all(f"Fact {i}." in context for i in range(5))
    assert detail in context and "Fact 5." not in context


@pytest.mark.parametrize("tagged", [False, True])
def test_legacy_preambles_cannot_crowd_out_the_best_body(services, monkeypatch, tagged):
    from search import notes as note_search
    from search import document_index

    services.store.ensure_collection_exists(3)
    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    paths = [f"Atlas/{n}.md" for n in range(125)]
    monkeypatch.setattr(document_index, "tagged_paths", lambda tags: iter(paths))
    monkeypatch.setattr(document_index, "filename_candidates", lambda terms: (
        {"path": path, "filename": path.split("/")[-1]} for path in paths
    ))
    points = []
    for i, path in enumerate(paths):
        common = dict(path=path, hash=path, chunk_count=2, chunk_version=2)
        points.extend([
            PointStruct(id=i, vector=[100.0, 1., 0.], payload=dict(
                common, chunk_index=0, chunk_text="#Atlas #Ops\n\n---")),
            PointStruct(id=200+i, vector=[float(i+1), 5., 0.], payload=dict(
                common, chunk_index=1, chunk_text=f"Process {i}.")),
        ])
    if tagged:
        points.append(PointStruct(id=500, vector=[1., 0., 0.], payload={
            "path": "outside.md", "chunk_text": "Not eligible",
        }))
    services.qdrant.upsert(collection_name=services.store.COLLECTION_NAME, points=points)
    results = note_search.search_relevant_notes("Atlas", limit=2, filter_tags=["Ops"] if tagged else None)
    assert [p.payload["path"] for p in results] == paths[-2:][::-1]
    assert all(p.payload["chunk_index"] == 1 for p in results)
    assert all(len(p.payload["retrieved_chunks"]) == 1 for p in results)
    services.embed.assert_called_once()
