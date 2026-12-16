from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from embed.chunker import chunk_document
from rag.context import MAX_EVIDENCE_TOKENS, MAX_NOTE_TOKENS, note_context


def test_legacy_prefix_cannot_hide_matched_evidence():
    payload = {"chunk_text": "The answer is DELTA-42.", "parent_text": "Old introduction."}
    assert note_context(payload).startswith("The answer is DELTA-42.")


def test_neighborhood_does_not_duplicate_evidence():
    payload = {"chunk_text": "Evidence.", "parent_text": "Before.\nEvidence.\nAfter."}
    context = note_context(payload)
    assert context.startswith("Evidence.")
    assert context.count("Evidence.") == 1
    assert "Before." in context and "After." in context


def test_legacy_full_document_and_empty_payload():
    assert note_context({"text": "Legacy document."}) == "Legacy document."
    assert note_context({}) == ""


def test_multiple_hits_budget_neighbors_only_after_preserving_the_fifth_passage():
    from rag.context import MULTI_HIT_NEIGHBOR_TOKENS
    from embed.chunker import _count_tokens

    passages = [{"text": "word " * 506 + f"Fact {i}."} for i in range(5)]
    assert all(_count_tokens(p["text"]) <= 512 for p in passages)
    result = note_context({
        "retrieved_chunks": passages,
        "parent_text": "Nearby" + " word" * 600 + " Distant.",
    })
    body, suffix = result.rsplit("\n\n", 1)
    assert all(p["text"] in body for p in passages)
    assert suffix.startswith("Nearby") and "Distant." not in suffix
    assert _count_tokens(suffix) <= MULTI_HIT_NEIGHBOR_TOKENS


def test_window_keeps_the_nearest_condition_on_both_sides_of_the_best_hit():
    context = note_context({
        "retrieved_chunks": [{"text": "Limit: 100"}, {"text": "Billing: monthly"}],
        "parent_text": "힣" * 400 + " Applies to members.\nLimit: 100\nExcept guests. " + "栃" * 400,
    })
    assert "Applies to members." in context and "Except guests." in context
    assert context.count("Limit: 100") == 1
    assert "\ufffd" not in context


def retention_hit():
    prefix = (
        "## Retention\nThe following retention period applies to the archived copies "
        "of customer support documents in the shared folder after the project has "
        "been closed.\nLimit: "
    )
    first, second = chunk_document({
        "text": prefix + "10\n" + prefix + "100 days",
        "filename": "limits.md", "path": "limits.md", "tags": [], "hash": "v1", "mtime": 0,
    })
    assert second["chunk_text"].endswith("Limit: 100 days")
    return SimpleNamespace(id=2, score=0.7, payload={
        **first, "retrieved_chunks": [{"text": first["chunk_text"]}],
    })


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("longer", ["Limit: 100 days", "Limit: 10 days", "Old Limit: 10"])
def test_evidence_deduplication_keeps_longer_neighbor_intact(legacy, longer):
    fact = "Limit: 10"
    payload = {"chunk_text": fact, "parent_text": f"{longer}\n\n{fact}"}
    if not legacy:
        payload["retrieved_chunks"] = [{"text": fact}]
    assert note_context(payload) == f"{fact}\n\n{longer}"


@pytest.mark.parametrize("char", ["힣", "栃"])
@pytest.mark.parametrize("limit", [MAX_EVIDENCE_TOKENS, MAX_NOTE_TOKENS])
def test_token_cut_preserves_complete_characters_including_literal_replacement(char, limit):
    from embed.chunker import _count_tokens

    first = "Literal \ufffd."
    prefix = first + ("\n\n" if limit == MAX_NOTE_TOKENS else "")
    fill = " note" * (limit - _count_tokens(prefix) - 1)
    assert _count_tokens(prefix + fill) == limit - 1
    tail = fill + char + " end"
    payload = {"retrieved_chunks": [{"text": first + tail}]}
    if limit == MAX_NOTE_TOKENS:
        # Keep the parent prefix stable when note_context strips leading space.
        tail = tail.lstrip()
        payload = {"retrieved_chunks": [{"text": first}], "parent_text": tail}
    expected = prefix + tail.removesuffix(char + " end")
    assert _count_tokens(expected) == limit - 1
    assert note_context(payload) == expected


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("followup", [False, True])
def test_all_answer_paths_include_retrieved_evidence(services, monkeypatch, streaming, followup):
    from rag import generator
    hit = SimpleNamespace(
        id=1, score=0.8,
        payload={"filename": "long.md", "chunk_text": "DELTA-42 is the recovery code.",
                 "parent_text": "An unrelated introduction.", "tags": [],
                 "retrieved_chunks": [{"text": "DELTA-42 is the recovery code."},
                                      {"text": "Recovery needs two approvals."}]},
    )
    monkeypatch.setattr(generator, "search_relevant_notes", lambda *a, **k: [hit, retention_hit()])
    monkeypatch.setattr(generator, "_rewrite_query_standalone", lambda query, history: query)
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15)
    response = SimpleNamespace(
        status="completed", output_text="DELTA-42 [1]",
        usage=usage,
    )
    events = [SimpleNamespace(type="response.output_text.delta", delta="DELTA-42 [1]"),
              SimpleNamespace(type="response.completed", response=response)]
    create = Mock(return_value=iter(events) if streaming else response)
    monkeypatch.setattr(generator.openai_client.responses, "create", create)
    function = generator.generate_answer_stream if streaming else generator.generate_answer_with_rag
    history = [{"role": "user", "content": "Recovery"}] if followup else []
    result = function("What is the code?", history=history)
    if streaming:
        list(result)
    messages = create.call_args.kwargs["input"]
    assert messages[0]["content"] == generator._answer_system_prompt("auto", "What is the code?")
    assert "DELTA-42 is the recovery code." in messages[-1]["content"]
    assert "Recovery needs two approvals." in messages[-1]["content"]
    assert "Limit: 10\n\n## Retention" in messages[-1]["content"]
    assert "Limit: 100 days" in messages[-1]["content"]


@pytest.mark.parametrize("method", ["lexical", "hybrid"])
@pytest.mark.parametrize("followup", [False, True])
def test_trace_matches_answer_input_not_preview_or_history(services, monkeypatch, method, followup):
    from rag import generator

    first = "前" * 501 + " Answer: delta."
    body = first + "\n\nOther fact.\n\nNearby."
    hit = SimpleNamespace(id="A", score=0.9, payload={
        "filename": "file.md", "tags": ["demo"], "path": "folder/file.md", "hash": "rev",
        "chunk_text": first, "parent_text": "Nearby.", "retrieval_method": method,
        "retrieved_chunks": [{"text": first, "id": "p1"}, {"text": first, "id": "duplicate"},
                             {"text": "Other fact.", "id": "p2"}],
    })
    if method == "hybrid":
        hit.payload["chunk_version"] = 3
    other = SimpleNamespace(id="B", score=0.8, payload={"filename": "b.md", "text": "Other fact."})
    search = Mock(return_value=[hit, hit, other])
    monkeypatch.setattr(generator, "search_relevant_notes", search)
    monkeypatch.setattr(generator, "_rewrite_query_standalone", lambda *args: "Standalone search")
    history = [{"role": "assistant", "content": "Not a source."}] if followup else []
    args = ("What is the answer?", history, 3, False, "en", generator.CHAT_MODEL)
    trace = []
    messages, sources = generator._answer_input(*args, trace=trace)
    assert (messages, sources) == generator._answer_input(*args)
    assert search.call_args.args[0] == ("Standalone search" if followup else args[0])
    assert [s.source_id for s in trace] == [s["id"] for s in sources] == [1, 2]
    assert "delta" not in sources[0]["text"]
    assert [s.text for s in trace] == [body, "Other fact."]
    assert messages[-1]["content"] == (
        f"관련 노트:\n\n[노트 1: file.md]\n태그: #demo\n{body}\n\n"
        "[노트 2: b.md]\n태그: 없음\nOther fact.\n\n\n\n질문: What is the answer?"
    )
    note = trace[0]
    assert (note.path, note.document_hash, note.chunk_version) == ("folder/file.md", "rev", hit.payload.get("chunk_version"))
    assert not note.truncated and not trace[1].spans
    assert [body[s.start:s.end] for s in note.spans] == [first, "Other fact."]
    assert [s.chunk_id for s in note.spans] == (["p1", "p2"] if method == "hybrid" else [None, None])
    assert [s.excerpt_id for s in note.spans] == (["p1", "p2"] if method == "lexical" else [None, None])
    assert "folder/file.md" not in str(sources) + repr(trace)
    search.return_value = []
    assert generator._answer_input(*args, trace=trace)[1] == trace == []


def test_trace_excludes_generated_lookup_but_includes_source_table(services, monkeypatch):
    from rag import generator

    anchor = "운영 설정표에서 RenderLag 기본값은 14 ms이다."
    table = "Active defaults:\n| staging | RenderLag | 4 ms |"
    hits = [SimpleNamespace(id=i, score=.7, payload={"text": text}) for i, text in enumerate([table, anchor])]
    monkeypatch.setattr(generator, "search_relevant_notes", lambda *a, **kw: hits)
    query = "#Ops Compare production and staging RenderLag defaults"
    trace = []
    messages, _ = generator._answer_input(query, None, 5, False, "en", generator.CHAT_MODEL, trace=trace)
    assert "Default lookup" in messages[-1]["content"]
    assert [(s.source_id, s.text) for s in trace] == [(1, table), (2, anchor)]
