from types import SimpleNamespace

import pytest


def legacy_note(filename, text):
    return SimpleNamespace(score=0.8, payload={"filename": filename, "text": text})


@pytest.mark.parametrize("expanded, budget", [(False, 110000), (True, 180000)])
def test_context_budget_includes_headers_separators_and_omission_marker(services, expanded, budget):
    from rag.generator import _prepare_context, count_tokens

    # Place the old per-part cutoff inside a multi-token Korean character.
    headers = [f"[노트 {i}: {i}.md]\n태그: 없음\n" for i in (1, 2)]
    remaining = budget - sum(map(count_tokens, headers)) - count_tokens("First fact")
    prefix = "note" + " note" * (remaining - 2)
    assert count_tokens(prefix) == remaining - 1
    hits = [
        legacy_note("1.md", "First fact"),
        legacy_note("2.md", prefix + "힣" + " end" * 100),
    ]

    context, sources, reported = _prepare_context(hits, 2, expanded)

    assert [s["filename"] for s in sources] == ["1.md", "2.md"]
    assert "First fact" in context and "note note" in context
    assert context.rstrip().endswith("...(생략)")
    assert "\ufffd" not in context
    assert reported == count_tokens(context) <= budget


def test_untruncated_context_reports_exact_token_count(services):
    from rag.generator import _prepare_context, count_tokens

    hits = [legacy_note("a.md", "First"), legacy_note("b.md", "Second")]
    context, _, reported = _prepare_context(hits, 2, False)

    assert reported == count_tokens(context)


def test_optional_passage_never_displaces_a_later_source(services):
    from rag.generator import _prepare_context, count_tokens

    first = legacy_note("first.md", "")
    first.payload["retrieved_chunks"] = [{"text": f"Fact {i}."} for i in range(5)]
    later = legacy_note("last.md", "Last condition.")
    tiny, _, _ = _prepare_context([first, later], 2, False)
    later.payload["text"] = " later" * (110000 - count_tokens(tiny) - 5) + " Last condition."
    baseline = _prepare_context([first, later], 2, False)
    assert baseline[0].rstrip().endswith("Last condition.")
    first.payload["supplement"] = " optional" * 80
    assert "optional" in _prepare_context([first], 1, False)[0]
    assert _prepare_context(iter([first, later]), 2, False) == baseline


def test_trace_discards_failed_budget_attempts(services, monkeypatch):
    from rag import generator

    first, last = legacy_note("first.md", ""), legacy_note("last.md", "Last fact.")
    first.payload["retrieved_chunks"] = [{"text": "Main fact.", "id": 12}]
    baseline = generator._prepare_context([first, last], 2, False)
    first.payload.update(supplement="Optional fact.", structured_evidence="| stage | 4 |")
    trace = []
    generator._prepare_context([first, last], 2, False, trace=trace)
    assert trace[0].text == "Main fact.\n\nOptional fact.\n\n| stage | 4 |"
    assert not trace[0].truncated
    monkeypatch.setattr(generator, "CONTEXT_BUDGET", baseline[2])
    assert generator._prepare_context([first, last], 2, False, trace=trace) == baseline
    assert [(s.source_id, s.text, s.truncated) for s in trace] == [
        (1, "Main fact.", True), (2, "Last fact.", False),
    ]


@pytest.mark.parametrize("budget", ["passage", "total"])
def test_trace_clips_ids_and_body_without_fabricating_omission_text(services, monkeypatch, budget):
    from rag import context, generator

    if budget == "total":
        monkeypatch.setattr(generator, "CONTEXT_BUDGET", 160)
    else:
        monkeypatch.setattr(context, "MAX_EVIDENCE_TOKENS", 160)
    hit = legacy_note("a.md", "")
    hit.payload["retrieved_chunks"] = [
        {"text": "note" + " note" * 400 + " end", "id": "A"}, {"text": "Omitted.", "id": "B"},
    ]
    trace = []
    rendered, _, _ = generator._prepare_context([hit], 1, False, trace=trace)
    note, = trace
    suffix = "...(생략)" if budget == "total" else ""
    assert rendered == f"[노트 1: a.md]\n태그: 없음\n{note.text}{suffix}\n\n"
    assert note.truncated and "end" not in note.text
    assert [(s.chunk_id, s.start, s.end) for s in note.spans] == [("A", 0, len(note.text))]
