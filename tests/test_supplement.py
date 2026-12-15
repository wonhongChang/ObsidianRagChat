"""A supplementary passage must not displace the original ranking or evidence."""
from copy import deepcopy

import pytest
from qdrant_client.models import ScoredPoint

from rag import retrieval
from rag.context import note_context


def hit(rank, path="a.md", **changes):
    return ScoredPoint(id=rank, version=1, score=1 - rank / 100, payload={
        "path": path, "hash": path, "chunk_version": 3, "chunk_index": rank * 3,
        "chunk_text": f"Fact {rank}.", "section": "", **changes,
    })


def test_only_one_supplement_across_documents_and_no_rank_or_evidence_changes():
    hits = [hit(i, "a.md" if i % 2 else "b.md") for i in range(1, 11)]
    hits.extend([
        hit(11, chunk_text="retry interval: unspecified"),  # No structural link.
        hit(12, "b.md", chunk_text="Retry interval: 4s", chunk_index=29),
        hit(13, chunk_text="Retry interval: 5s", section="Retry interval"),
    ])
    docs = retrieval.fuse_document_ranks(hits, ["a.md", "b.md"], [], 2)
    before = deepcopy(docs)

    retrieval.supplement_evidence("retry interval", docs, hits)

    assert note_context(docs[1].payload) == note_context(before[1].payload) + "\n\nRetry interval: 4s"
    assert docs[1].payload.pop("supplement") == "Retry interval: 4s"
    assert docs == before
    assert all("supplement" not in p.payload for p in hits)


@pytest.mark.parametrize("query", ["retry interval", "재시도 간격", "再試行 間隔"])
def test_tenth_distinct_passage_can_match_by_heading(query):
    hits = [hit(i) for i in range(1, 10)]
    hits.append(hit(10, chunk_text="Fact 8."))
    hits.append(hit(11, section=query, chunk_text=f"{query}: 30s"))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)

    retrieval.supplement_evidence(query, [doc], hits)

    assert doc.payload["supplement"] == f"{query}: 30s"
    assert len(doc.payload["retrieved_chunks"]) == 5


@pytest.mark.parametrize("changes", [
    {"path": "outside.md"}, {"hash": "old"}, {"chunk_version": 2},
    {"section": "Retry"}, {"chunk_text": "Retry retry retry."},
    {"chunk_text": "Retry intervals."}, {"chunk_text": "Retry archive."},
])
def test_rejects_ineligible_evidence(changes):
    hits = [hit(i) for i in range(1, 6)]
    candidate = hit(6, section="Retry interval", chunk_text="Retry interval: 30s")
    candidate.payload.update(changes)
    hits.append(candidate)
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)

    retrieval.supplement_evidence("#archive retry interval", [doc], hits)

    assert "supplement" not in doc.payload


@pytest.mark.parametrize("size", [128, 129])
def test_supplement_must_fit_with_separator_without_truncation(size):
    from embed.chunker import _count_tokens

    text = "Retry interval"
    text += " extra" * (size - _count_tokens("\n\n" + text))
    assert _count_tokens("\n\n" + text) == size
    hits = [hit(i) for i in range(1, 6)]
    hits.append(hit(6, section="Retry interval", chunk_text=text))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)

    retrieval.supplement_evidence("retry interval", [doc], hits)

    assert doc.payload.get("supplement") == (text if size == 128 else None)


def test_existing_neighbor_is_not_repeated_and_eleventh_match_is_out_of_bounds():
    hits = [hit(i) for i in range(1, 11)]
    hits[0].payload["parent_text"] = "Retry interval: 30s"
    hits[5].payload.update(section="Retry interval", chunk_text="Retry interval: 30s")
    hits.append(hit(11, section="Retry interval", chunk_text="Retry interval: 60s"))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)

    retrieval.supplement_evidence("retry interval", [doc], hits)

    assert "supplement" not in doc.payload
    assert note_context(doc.payload).count("Retry interval") == 1


@pytest.mark.parametrize("parent,include", [
    ("Archive limit: 100", True),
    ("Policy\r\nArchive limit: 10\r\nFinal", False),
])
def test_number_prefix_is_not_a_duplicate_passage(parent, include):
    hits = [hit(i) for i in range(1, 6)]
    hits[0].payload["parent_text"] = parent
    hits.append(hit(6, chunk_text="Archive limit: 10", section="Archive limit"))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    retrieval.supplement_evidence("archive limit", [doc], hits)
    assert ("supplement" in doc.payload) is include


def test_full_evidence_budget_keeps_existing_context_intact():
    hits = [hit(i, chunk_text=str(i) + " detail" * 510) for i in range(1, 6)]
    hits.append(hit(6, section="Retry interval", chunk_text="Retry interval" + " extra" * 100))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    before = note_context(doc.payload)
    retrieval.supplement_evidence("retry interval", [doc], hits)
    assert "supplement" not in doc.payload and note_context(doc.payload) == before


def test_unusable_candidate_cannot_break_search_or_supply_stale_query_data():
    hits = [hit(i, supplement="From an earlier query") for i in range(1, 6)]
    hits.append(hit(6, section="Retry interval", chunk_text="Retry interval <|endoftext|>"))
    doc, = retrieval.fuse_document_ranks(hits, ["a.md"], [], 1)
    retrieval.supplement_evidence("retry interval", [doc], hits)
    assert "supplement" not in doc.payload
