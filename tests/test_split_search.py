"""Split searches are optional and must stay inside the original candidate pool."""
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from qdrant_client.models import PointStruct

from rag.comparison import folder_subjects, split_winner


QUESTION = "Atlas에서 구독 내역과 결제 내역을 각각 비교해 줘"
SUBJECTS = ["구독 내역", "결제 내역"]


def path(i):
    return f"Projects/Atlas/{i}.md"


@pytest.fixture
def search(services, monkeypatch):
    from search import notes as note_search
    from search import document_index

    services.store.ensure_collection_exists(3)
    services.qdrant.upsert(collection_name=services.store.COLLECTION_NAME, points=[
        PointStruct(id=i, vector=[7. - i, float(i), 0.], payload={
            "path": path(i) if i != 7 else "Other/7.md",
            "hash": str(i), "chunk_version": 3, "chunk_count": 1,
            "chunk_text": f"Detail {i}.",
        }) for i in range(1, 8)
    ])
    # The best match for the second subject is outside the named folder.
    embed = Mock(side_effect=lambda texts, **kw: [[1., 0., 0.], [0., 1., 0.]] if texts == SUBJECTS else [[1., 0., 0.]])
    batch = Mock(wraps=services.qdrant.query_batch_points)
    title = Mock(return_value=[])
    body = Mock(return_value=None)
    monkeypatch.setattr(note_search, "embed_texts", embed)
    monkeypatch.setattr(services.qdrant, "query_batch_points", batch)
    monkeypatch.setattr(document_index, "tagged_paths", lambda tags: (path(i) for i in range(1, 7)))
    monkeypatch.setattr(document_index, "filename_candidates", title)
    monkeypatch.setattr(document_index, "body_leader", body)
    return SimpleNamespace(run=note_search.search_relevant_notes, embed=embed, batch=batch, title=title, body=body)


def test_split_confirms_one_subject_and_recovers_the_other_in_one_batch(search):
    result = search.run(QUESTION)
    assert [x.id for x in result] == [1, 2, 3, 4, 6]
    assert search.embed.call_args_list == [call([QUESTION]), call(SUBJECTS, timeout=5)]
    search.batch.assert_called_once()
    requests = search.batch.call_args.kwargs["requests"]
    assert len(requests) == 2
    for request in requests:
        assert set(request.filter.must[0].match.any) == {path(i) for i in range(1, 7)}
    assert result[-1].payload["retrieved_chunks"][0]["text"] == "Detail 6."


@pytest.mark.parametrize("case", ["small", "tag", "leader", "body_error", "title_error", "ordinary"])
def test_no_extra_embedding_when_ineligible(search, case):
    query = "Atlas에서 결제 내역을 찾아줘" if case == "ordinary" else QUESTION
    if case == "leader":
        search.body.return_value = (path(6), "6")
    if case == "body_error":
        search.body.side_effect = RuntimeError()
    if case == "title_error":
        search.title.side_effect = RuntimeError()
    limit = 4 if case == "small" else 5
    hits = search.run(query, limit=limit, filter_tags=["ops"] if case == "tag" else None)
    expected = [1, 2, 3, 4, 6 if case == "leader" else 5]
    assert [d.id for d in hits] == expected[:limit]
    search.embed.assert_called_once_with([query])
    search.batch.assert_not_called()


@pytest.mark.parametrize("failure", ["incomplete", "embedding", "batch", "partial"])
def test_optional_lookup_failure_returns_original_ranking(search, failure):
    if failure in {"incomplete", "embedding"}:
        search.embed.side_effect = [[[1., 0., 0.]], RuntimeError() if failure == "embedding" else [None]]
    elif failure == "batch":
        search.batch.side_effect = RuntimeError()
    else:
        search.batch.return_value = []
    assert [x.id for x in search.run(QUESTION)] == [1, 2, 3, 4, 5]


def note(i):
    return SimpleNamespace(id=i, payload={"path": path(i), "hash": str(i), "chunk_version": 3}, score=.8)


@pytest.mark.parametrize("case", ["same", "outside", "tie", "stale", "version", "no_anchor", "last"])
def test_both_subjects_must_have_compatible_distinct_winners(case):
    docs = [note(i) for i in range(1, 8)]
    scoped = {d.payload["path"]: d for d in docs}
    a, b = note(1), note(6)
    if case == "same":
        b = note(1)
    if case == "outside":
        b = note(8)
    if case == "stale":
        b.payload["hash"] = "new"
    if case == "version":
        b.payload["chunk_version"] = 4
    if case == "no_anchor":
        a = note(7)
    if case == "last":
        b = note(5)
    results = [SimpleNamespace(points=[a]), SimpleNamespace(points=[b, note(2)] if case == "tie" else [b])]
    assert split_winner(results, docs[:5], scoped) is None


@pytest.mark.parametrize("query", [
    "구독 내역과 결제 내역을 각각 비교해 줘",
    "Other에서 구독 내역과 결제 내역을 각각 비교해 줘",
    "Atlas에서 결제 내역과 결제 내역을 각각 비교해 줘",
    "Atlas에서 구독 내역과 결제 내역과 정산 내역을 각각 비교해 줘",
    "Atlas에서 분석 결과 보고서를 각각 비교해 줘",
    "Atlas에서 구독 내역과 결제 내역을 각각 읽어 줘",
    "Atlas에서 구독 내역과 결제 내역 각각 비교해 줘",
    "이전 질문\n" + QUESTION,
])
def test_ambiguous_scope_or_subjects_skip_split(query):
    assert folder_subjects(query, [note(i) for i in range(1, 6)], [note(6)]) is None


def test_mixed_folders_or_exhausted_candidates_skip_split():
    selected = [note(i) for i in range(1, 6)]
    assert folder_subjects(QUESTION, selected, []) is None
    selected[-1].payload["path"] = "Other/Atlas/5.md"
    assert folder_subjects(QUESTION, selected, [note(6)]) is None
    selected[-1].payload.pop("path")
    assert folder_subjects(QUESTION, selected, [note(6)]) is None


def test_optional_embedding_has_a_separate_no_retry_client(monkeypatch):
    from embed import embedder

    client = Mock()
    monkeypatch.setattr(embedder, "_runtime_client", lambda: client)
    temporary = client.with_options.return_value
    temporary.embeddings.create.return_value.data = [
        SimpleNamespace(index=i, embedding=[float(i)]) for i in (1, 0)
    ]
    assert embedder.embed_texts(SUBJECTS, timeout=5) == [[0.], [1.]]
    client.with_options.assert_called_once_with(timeout=5, max_retries=0)
    client.embeddings.create.assert_not_called()
