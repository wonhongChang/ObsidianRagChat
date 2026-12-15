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
