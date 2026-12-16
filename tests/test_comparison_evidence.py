"""Evidence needed to replace the fifth result of a tagged comparison."""
from types import SimpleNamespace

import pytest

from rag.comparison import default_evidence_index, tagged_complement


QUERY = "#Ops Compare production and staging RenderLag"
ANCHOR = "운영 설정표에서 RenderLag 기본값은 14 ms이다."
ROW = "| staging | RenderLag | 4 ms |"


def note(rank, text, score=None):
    return SimpleNamespace(id=rank, score=1 - rank * .04 if score is None else score, payload={
        "path": f"ops/{rank}.md", "hash": str(rank), "chunk_version": 3,
        "retrieved_chunks": [{"text": text}],
    })


def shortlist(anchor=ANCHOR, last="Production owner: support."):
    return [
        note(1, anchor),
        note(2, "Staging owner: support."),
        note(3, "Production status: online."),
        note(4, "Staging status: online."),
        note(5, last),
    ]


@pytest.mark.parametrize("last", [
    "ステージングの描画遅延の既定値は 4 ms です。",
    "스테이징의 화면 지연 기본값은 4 ms이다.",
    "스테이징의 화면 지연 기본값은 4.5 ms이다.",
])
def test_keep_missing_side_value_even_without_literal_identifier(last):
    selected = shortlist(last=last)
    candidate = note(6, "Staging RenderLag: 11 ms.")
    assert tagged_complement(QUERY, selected, [candidate]) is None


@pytest.mark.parametrize("text", [
    "Staging RenderLag is excluded from this configuration.",
    "Staging RenderLag: deprecated.",
    "Staging RenderLag measured 11 ms.",
    "Staging owner: support.\nProduction RenderLag: 4 ms.",
    "| staging | InputLag | 4 ms | on |\n| production | RenderLag | 14 ms | on |",
    "| not staging | RenderLag | 4 ms |",
    "| pre-staging | RenderLag | 4 ms |",
    "| staging | RenderLag | 4 mm |",
])
def test_exclusion_is_not_an_answer(text):
    assert tagged_complement(QUERY, shortlist(), [note(6, text)]) is None


@pytest.mark.parametrize("version,valid", [("v2.4.1", True), ("v2.4.10", False)])
def test_release_must_match_exactly(version, valid):
    selected = shortlist(anchor="Production RenderLag v2.4.1: 14 ms.")
    candidate = note(6, f"Staging RenderLag {version}: 4 ms.")
    result = tagged_complement(QUERY + " for v2.4.1", selected, [candidate])
    assert result is (candidate if valid else None)


@pytest.mark.parametrize("definition,row", [
    ("", ROW),
    (" raster delay is the English name for RenderLag.", "| staging | raster delay | 4 ms |"),
])
def test_explicit_table_row_can_supply_the_missing_value_at_a_lower_score(definition, row):
    selected = shortlist(anchor=ANCHOR + definition)
    candidate = note(6, row, selected[-1].score * .70)
    assert tagged_complement(QUERY, selected, [candidate]) is candidate


@pytest.mark.parametrize("text", [
    "Staging RenderLag: 4 ms.",
    "| staging | raster delay | 4 ms |",  # No alias definition in the anchor.
    "| staging | InputLag | 4 ms |",
    "| staging | InputLag | 4 ms |\n| production | RenderLag | 14 ms |",
    "| staging and production | RenderLag | 4 ms |",
    "| staging | RenderLag | pending |",
])
def test_weak_match_needs_scope_identifier_and_value_in_one_row(text):
    selected = shortlist()
    candidate = note(6, text, selected[-1].score * .89)
    assert tagged_complement(QUERY, selected, [candidate]) is None


@pytest.mark.parametrize("missing", ["path", "hash", "chunk_version"])
def test_even_a_table_row_needs_source_metadata(missing):
    selected = shortlist()
    candidate = note(6, ROW, selected[-1].score * .70)
    candidate.payload.pop(missing)
    assert tagged_complement(QUERY, selected, [candidate]) is None


@pytest.mark.parametrize("ratio", [-.01, 0, 1], ids=["negative", "zero", "tied-with-cutoff"])
def test_table_row_needs_a_positive_score_below_the_cutoff(ratio):
    selected = shortlist()
    candidate = note(6, ROW, selected[-1].score * ratio)
    assert tagged_complement(QUERY, selected, [candidate]) is None


def test_two_eligible_rows_are_ambiguous_even_at_distinct_scores():
    selected = shortlist()
    remaining = [
        note(6, ROW, selected[-1].score * .80),
        note(7, "| staging | RenderLag | 6 ms |", selected[-1].score * .70),
    ]
    assert tagged_complement(QUERY, selected, remaining) is None


DEFAULTS = QUERY + " defaults"
TABLE = "Active defaults:\n" + ROW


def test_default_index_points_back_to_the_actual_sources_and_alias():
    alias = "raster delay"
    index = default_evidence_index(DEFAULTS, [
        TABLE.replace("RenderLag", alias), "Other unrelated passage.",
        ANCHOR + " raster delay is an alias for RenderLag.",
    ])
    assert "production: 14 ms [노트 3]" in index
    assert "staging (listed as raster delay): 4 ms [노트 1][노트 3]" in index


@pytest.mark.parametrize("value", [
    "-5 ms", "+5 ms", "−5 ms", "1,200 ms", "1 200 ms", "10-15 ms", "10 to 15 ms",
    "≤5 ms", "at most 5 ms", "5 ms or more", "5 ms/s", "5 ms ± 2", "5 ms 미만", "5 ms以上",
])
def test_default_index_never_turns_part_of_an_expression_into_a_value(value):
    anchor = f"Production RenderLag default is {value}."
    assert default_evidence_index(DEFAULTS, [anchor, TABLE]) == ""


@pytest.mark.parametrize("anchor,expected", [
    ("Production RenderLag defaults to 0.75 ms.", "0.75 ms"),
    ("Production default for RenderLag: 5ms", "5ms"),
    ("운영 RenderLag 기본값은 5밀리초입니다.", "5밀리초"),
    ("本番 RenderLag の初期値は5ミリ秒です。", "5ミリ秒"),
])
def test_default_index_preserves_direct_assignments(anchor, expected):
    index = default_evidence_index(DEFAULTS, [anchor, TABLE])
    assert f"production: {expected} [노트 1]" in index


@pytest.mark.parametrize("query,bodies", [
    (QUERY, [ANCHOR, TABLE]),
    (DEFAULTS, ["Production RenderLag no longer defaults to 5 ms.", TABLE]),
    (DEFAULTS, ["Production RenderLag changed from its default to 5 ms.", TABLE]),
    (DEFAULTS, ["Instead of the default, production RenderLag is 5 ms.", TABLE]),
    (DEFAULTS, ["운영 RenderLag 이전 기본값은 5 ms이다.", TABLE]),
    (DEFAULTS, ["本番 RenderLag の旧初期値は5ミリ秒です。", TABLE]),
    (DEFAULTS, [ANCHOR, "Former defaults:\n" + ROW]),
    (DEFAULTS.removeprefix("#Ops "), [ANCHOR, TABLE]),
    (DEFAULTS + " in 4.2", [ANCHOR, TABLE]),
    (DEFAULTS, [ANCHOR, "Release 2.4\n" + TABLE]),
    (DEFAULTS, [ANCHOR, ROW]),
    (DEFAULTS, [ANCHOR, "Not defaults\n" + ROW]),
    (DEFAULTS, [ANCHOR, "기본값 아님\n" + ROW]),
    (DEFAULTS, [ANCHOR, "初期値ではない\n" + ROW]),
    (DEFAULTS, [ANCHOR, TABLE, TABLE.replace("4 ms", "7 ms")]),
    (DEFAULTS, [ANCHOR, TABLE.replace("4 ms", "4 mm")]),
    (DEFAULTS, [ANCHOR, TABLE.replace("RenderLag", "RenderTime")]),
    (DEFAULTS, [ANCHOR, TABLE.replace("staging", "non-staging")]),
    (DEFAULTS, [ANCHOR, TABLE, ANCHOR.replace("14", "15")]),
    (DEFAULTS, [ANCHOR + " raster delay is an alias for RenderLag.",
                TABLE.replace("RenderLag", "raster delay"), "raster delay is an alias for DrawLag."]),
])
def test_no_default_index_if_unsupported_or_ambiguous(query, bodies):
    assert default_evidence_index(query, bodies) == ""


@pytest.mark.parametrize("scenario", ["pair", "budget", "follow-up", "one source", "clipped", "signed"])
def test_lookup_never_displaces_original_evidence(services, monkeypatch, scenario):
    from rag import generator

    anchor = ANCHOR.replace("14", "-14") if scenario == "signed" else ANCHOR
    hits = [note(1, anchor), note(2, TABLE)]
    if scenario == "clipped":
        hits[0].payload["parent_text"] = " Other details." * 2500
    for hit in hits:
        hit.payload.update(filename=f"entry{hit.id}.md", tags=["Ops"])
    if scenario == "one source":
        hits.pop()
    original, sources, used = generator._prepare_context(hits, 5, False)
    monkeypatch.setattr(generator, "search_relevant_notes", lambda *a, **kw: hits)
    monkeypatch.setattr(generator, "_rewrite_query_standalone", lambda q, h: q)
    if scenario == "budget":
        monkeypatch.setattr(generator, "CONTEXT_BUDGET", used)
    history = [{"role": "user", "content": QUERY}] if scenario == "follow-up" else None
    trace = []
    messages, actual = generator._answer_input(DEFAULTS, history, 5, False, "auto", generator.CHAT_MODEL, trace=trace)
    assert sources == actual
    assert trace[0].truncated == (scenario == "clipped")
    assert anchor in trace[0].text
    assert original in messages[-1]["content"]
    assert ("Default lookup" in messages[-1]["content"]) == (scenario == "pair")
    assert ("default lookup" in messages[0]["content"]) == (scenario == "pair")
