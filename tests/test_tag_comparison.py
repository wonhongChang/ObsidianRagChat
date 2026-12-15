"""Only an unambiguous missing side of a tagged comparison can claim the final slot."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from qdrant_client.models import PointStruct

from rag.comparison import tagged_complement


QUERY = "#Ops Compare production and staging timeout"
PASSAGES = [
    "Production timeout: 7 seconds.",
    "Staging owner: support.",
    "Production status: online.",
    "Staging status: online.",
    "Production owner: support.",
    "Staging timeout: 3 seconds.",
]


def note(i, text):
    return SimpleNamespace(id=i, score=1 - i * .04, payload={
        "path": f"ops/{i}.md", "hash": str(i), "chunk_version": 3,
        "retrieved_chunks": [{"text": text}],
    })


@pytest.fixture
def notes():
    return [note(i, text) for i, text in enumerate(PASSAGES, 1)]


@pytest.mark.parametrize("query", [
    QUERY, "#Ops 운영과 스테이징의 timeout을 각각 알려줘",
    "#Ops 本番とステージングの timeout を比較して",
])
def test_comparison_needs_scope_and_setting_together(notes, query):
    before = deepcopy(notes)
    assert tagged_complement(query, notes[:5], notes[5:]) is notes[5]
    assert notes == before


@pytest.mark.parametrize("query", [
    "#timeout Compare production and staging",  # A tag is not a setting.
    "#staging Compare production timeout",
    "#Ops Compare production and staging retry",
    "#Ops Compare production and staging timeout and development timeout",
    "#Ops Compare production and staging ms",
])
def test_ambiguous_or_missing_anchor_is_not_enough(notes, query):
    assert tagged_complement(query, notes[:5], notes[5:]) is None


@pytest.mark.parametrize("case", [
    "already covered", "no anchor", "last anchor", "unique last clue", "unique last version",
    "tag only", "supplement", "tie", "tie at cutoff", "weak", "negative",
    "missing path", "missing hash", "missing chunk_version",
])
def test_protect_existing_evidence_and_skip_unreliable_candidates(notes, case):
    query = QUERY
    if case == "already covered":
        notes[2] = note(3, "Staging timeout: 4 seconds.")
    elif case == "no anchor":
        notes[0] = note(1, "Production owner: support.")
    elif case == "last anchor":
        notes[0], notes[4] = notes[4], notes[0]
    elif case == "unique last clue":
        query += " for uploads"
        notes[4] = note(5, "Production uploads.")
    elif case == "unique last version":
        query += " for v1.8.2"
        notes[4] = note(5, "Production v1.8.2.")
    elif case == "tag only":
        notes[5] = note(6, "Staging owner: support. #timeout")
    elif case == "supplement":
        notes[4].payload["supplement"] = "Additional condition."
    elif case == "tie":
        notes.append(note(7, "Staging timeout: 9 seconds."))
        notes[6].score = notes[5].score
    elif case == "tie at cutoff":
        notes.append(note(7, "Staging timeout: 9 seconds."))
        notes[6].score = notes[5].score
        notes[5].score = notes[4].score
    elif case == "weak":
        notes[5].score = notes[4].score * .89
    elif case == "negative":
        notes[4].score = notes[5].score = -.01
    else:
        notes[5].payload.pop(case.removeprefix("missing "))
    assert tagged_complement(query, notes[:5], notes[5:]) is None


@pytest.mark.parametrize("query,limit,expected", [
    (QUERY, 5, [1, 2, 3, 4, 6]),
    (QUERY, 4, [1, 2, 3, 4]),
    (QUERY, 6, [1, 2, 3, 4, 5, 6]),
    ("#Ops production staging timeout", 5, [1, 2, 3, 4, 5]),
])
def test_reuses_only_tagged_hits_without_extra_requests(services, monkeypatch, query, limit, expected):
    from rag import generator
    from search import document_index

    services.store.ensure_collection_exists(3)
    # The best vector is outside the tag, and would make the winner ambiguous.
    services.qdrant.upsert(collection_name=services.store.COLLECTION_NAME, points=[
        PointStruct(id=i, vector=[10., float(i), 0.], payload={
            "path": f"ops/{i}.md", "hash": str(i), "chunk_version": 3,
            "chunk_count": 1, "chunk_index": 0, "chunk_text": text,
        }) for i, text in enumerate(["Staging timeout: 99 seconds.", *PASSAGES])
    ])
    scope = Mock(return_value=iter(f"ops/{i}.md" for i in range(1, 7)))
    lookup = Mock(wraps=services.qdrant.query_points)
    monkeypatch.setattr(document_index, "tagged_paths", scope)
    monkeypatch.setattr(document_index.es, "search", Mock(side_effect=AssertionError))
    monkeypatch.setattr(generator, "embed_texts", services.embed)
    monkeypatch.setattr(services.qdrant, "query_points", lookup)
    monkeypatch.setattr(services.qdrant, "query_batch_points", Mock(side_effect=AssertionError))

    hits = generator.search_relevant_notes(query, limit=limit, filter_tags=["Ops"])

    assert [h.id for h in hits] == expected
    assert [generator.note_context(h.payload) for h in hits] == [PASSAGES[i - 1] for i in expected]
    services.embed.assert_called_once_with([query])
    scope.assert_called_once_with(["Ops"])
    lookup.assert_called_once()
