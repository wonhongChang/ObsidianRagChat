"""Structured evidence can use spare space, never replace existing evidence."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from qdrant_client.models import ScoredPoint

from rag import retrieval
from rag.context import note_context


QUESTION = "What are the default arguments of the archive function?"
FUNCTION = "def archive_records(limit=40, days=7):\n    return limit * days"
TABLE = "| Component | Owner |\n|---|---|\n| Telemetry | Platform |"
FIELDS = "- `page_size`: rows\n- `sort_key`: order\n- `view_mode`: layout"


def hit(rank, text, path="a.md", **changes):
    return ScoredPoint(id=rank, version=1, score=1 - rank / 100, payload={
        "path": path, "filename": path, "hash": "revision", "chunk_version": 3,
        "chunk_index": rank, "chunk_text": text, "section": "", **changes,
    })


def primary(path="a.md", offset=0, clue="Archive records"):
    return [hit(i + offset, f"{clue}: part {i}", path) for i in range(1, 6)]


@pytest.mark.parametrize("query,clue,detail", [
    (QUESTION, "Archive records", FUNCTION),
    ("Archive 함수의 기본값은?", "Archive records", FUNCTION),
    ("Which team owns telemetry?", "Telemetry overview", TABLE),
    ("Which parameters are supported?", "page_size | sort_key", FIELDS),
    ("利用可能なパラメーターを教えて", "page_size | sort_key", FIELDS),
])
def test_structured_match_below_tenth_is_added_whole(query, clue, detail):
    hits = primary(clue=clue) + [hit(i, f"Other {i}") for i in range(6, 14)] + [hit(14, detail)]
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    doc.payload["supplement"] = "Existing exception."
    before = note_context(doc.payload)
    retrieval.add_structured_evidence(query, [doc], hits)
    assert note_context(doc.payload) == before + "\n\n" + detail


@pytest.mark.parametrize("query,clue,detail", [
    ("#archive What are the function defaults?", "Archive records", FUNCTION),
    (QUESTION, "Archive records", FUNCTION.replace("archive", "archived")),
    (QUESTION, "Archive records", "def archive_records(limit, days):"),
    ("Which team owns telemetry?", "Unrelated", TABLE),
    ("Which team owns telemetry?", "Telemetry overview", TABLE.replace("|---|---|\n", "")),
    ("Which parameters are supported?", "page_size", FIELDS),
    ("Which parameters are supported?", "page_size | sort_key | view_mode", FIELDS),
    (QUESTION, "Archive records", FUNCTION + "\n<|endoftext|>"),
])
def test_does_not_infer_a_match_from_weak_or_unsafe_clues(query, clue, detail):
    hits = primary(clue=clue) + [hit(6, detail)]
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    retrieval.add_structured_evidence(query, [doc], hits)
    assert "structured_evidence" not in doc.payload


@pytest.mark.parametrize("changes", [{"path": "outside.md"}, {"hash": "old"}, {"chunk_version": 2}])
def test_never_imports_another_path_or_generation(changes):
    hits = primary()
    hits[0].payload["structured_evidence"] = "Stale result."
    hits.append(hit(6, FUNCTION, **changes))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    retrieval.add_structured_evidence(QUESTION, [doc], hits)
    assert "structured_evidence" not in doc.payload


@pytest.mark.parametrize("missing", ["path", "hash", "chunk_version", "fifth_hit"])
def test_incomplete_evidence_is_not_eligible(missing):
    hits = primary() + [hit(6, FUNCTION)]
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    if missing == "fifth_hit":
        doc.payload["retrieved_chunks"].pop()
    else:
        for item in [doc, *hits]:
            item.payload.pop(missing)
    retrieval.add_structured_evidence(QUESTION, [doc], hits)
    assert "structured_evidence" not in doc.payload


def test_whole_query_gets_one_extra_without_mutating_candidates_or_scores():
    hits = primary() + primary("b.md", 5) + [hit(11, FUNCTION), hit(12, FUNCTION, "b.md")]
    docs = retrieval.fuse_document_ranks(hits, ["a.md", "b.md"], [], 2)
    before = deepcopy(docs)
    retrieval.add_structured_evidence(QUESTION, docs, hits)
    assert sum(bool(d.payload.pop("structured_evidence", None)) for d in docs) == 1
    assert docs == before and not any("structured_evidence" in h.payload for h in hits)


@pytest.mark.parametrize("location", ["parent_text", "supplement"])
def test_already_visible_fact_is_not_repeated(location):
    hits = primary() + [hit(6, FUNCTION)]
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    doc.payload[location] = FUNCTION
    retrieval.add_structured_evidence(QUESTION, [doc], hits)
    assert "structured_evidence" not in doc.payload
    assert note_context(doc.payload).count(FUNCTION) == 1


@pytest.mark.parametrize("size", [512, 513])
def test_whole_chunk_budget_counts_separator(size):
    from embed.chunker import _count_tokens

    detail = FUNCTION + " extra" * (size - _count_tokens("\n\n" + FUNCTION))
    assert _count_tokens("\n\n" + detail) == size
    hits = primary() + [hit(6, detail)]
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    retrieval.add_structured_evidence(QUESTION, [doc], hits)
    assert doc.payload.get("structured_evidence") == (detail if size == 512 else None)


def test_existing_supplement_counts_toward_note_budget():
    hits = [hit(i, f"Archive {i}" + " detail" * 495) for i in range(1, 6)]
    hits.append(hit(6, FUNCTION + " extra" * 40))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    doc.payload["supplement"] = "Existing" + " condition" * 90
    before = note_context(doc.payload)
    retrieval.add_structured_evidence(QUESTION, [doc], hits)
    assert note_context(doc.payload) == before


def test_global_overflow_drops_structured_before_prior_supplement(services):
    from rag.generator import _prepare_context, count_tokens

    hits = primary() + [hit(6, FUNCTION)]
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    doc.payload["supplement"] = "Existing exception."
    last = SimpleNamespace(score=0.5, payload={"filename": "z.md", "text": "Last fact."})
    tiny, _, _ = _prepare_context([doc, last], 2, False)
    last.payload["text"] = " next" * (110000 - count_tokens(tiny) - 5) + " Last fact."
    baseline = _prepare_context([doc, last], 2, False)
    assert "Existing exception." in baseline[0] and baseline[0].rstrip().endswith("Last fact.")
    retrieval.add_structured_evidence(QUESTION, [doc], hits)
    assert FUNCTION in note_context(doc.payload)
    assert _prepare_context(iter([doc, last]), 2, False) == baseline


def test_tagged_search_reuses_original_dense_hits(services, monkeypatch):
    from search import notes as note_search
    from search import document_index

    hits = primary() + [hit(6, FUNCTION)]
    lookup = Mock(return_value=SimpleNamespace(points=hits))
    monkeypatch.setattr(services.qdrant, "query_points", lookup)
    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    monkeypatch.setattr(document_index, "tagged_paths", lambda tags: iter(["a.md"]))
    doc, = note_search.search_relevant_notes(QUESTION, limit=1, filter_tags=["guide"])
    services.embed.assert_called_once_with([QUESTION])
    lookup.assert_called_once()
    assert doc.payload["structured_evidence"] == FUNCTION
