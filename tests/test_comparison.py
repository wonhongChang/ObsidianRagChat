"""A comparison may replace a redundant last result, never a unique clue."""
from copy import deepcopy

import pytest
from qdrant_client.models import ScoredPoint

from rag.comparison import complementary_note, is_comparison


@pytest.mark.parametrize("query", [
    "각각 알려줘", "결과를 비교해 줘", "두 방식의 차이는?",
    "Compare Atlas and Nova", "Atlas vs Nova", "List both estimates",
    "両方の値は？", "条件を比較して", "どう違う？",
])
def test_comparison_intent(query):
    assert is_comparison(query)


@pytest.mark.parametrize("query", ["", "  ", "List atlas invoices", "devserver", "영수증 조회", "請求書を探して"])
def test_no_comparison_intent(query):
    assert not is_comparison(query)


def note(rank, *passages):
    return ScoredPoint(id=rank, version=1, score=1 - rank / 100, payload={
        "path": f"{rank}.md", "hash": f"hash-{rank}",
        "retrieved_chunks": [{"text": text} for text in passages],
    })


def shortlist(first="atlas", second="billing"):
    return [note(i, term) for i, term in enumerate((first, first, second, second, first), 1)]


def paths(notes):
    return {doc.payload["path"] for doc in notes}


@pytest.mark.parametrize("intent,first,second,new", [
    ("Compare", "atlas", "billing", "sunset"),
    ("비교", "등록", "결제", "할인"),
    ("比較", "登録", "決済", "割引"),
])
def test_unique_candidate_connects_the_other_topic_to_a_missing_clue(intent, first, second, new):
    query = f"{intent} {first} {second} {new}"
    selected = shortlist(first, second)
    remaining = [note(6, first, new), note(7, second, new)]
    before = deepcopy(selected + remaining)

    candidate = complementary_note(query, selected, remaining, paths(selected + remaining))

    assert candidate == remaining[1]
    assert selected + remaining == before


QUERY = "compare atlas billing sunset"


@pytest.mark.parametrize("passages", [
    ("billing", "atlas"),             # No new term.
    ("atlas", "sunset"),              # Repeats the last topic.
    ("billing sunset", "unrelated"),  # Only one supporting passage.
    ("billing", "  "),
    ("billing", "compare the notes"),
    ("billing", "sunset2027"),
])
def test_weak_or_unrelated_match_does_not_win(passages):
    selected = shortlist()
    extra = [note(6, *passages)]
    assert complementary_note(QUERY, selected, extra, paths(selected + extra)) is None


@pytest.mark.parametrize("last", ["", "unrelated", "atlas trial", "atlas billing"])
def test_last_result_must_repeat_a_nonempty_set_of_clues(last):
    selected = shortlist()
    selected[3] = note(4, "shipping")
    selected[-1] = note(5, last)
    extra = [note(6, "shipping", "sunset")]
    assert complementary_note(QUERY + " trial shipping", selected, extra, paths(selected + extra)) is None


def test_one_earlier_note_is_not_enough_to_call_the_last_one_redundant():
    selected = shortlist()
    selected[1] = note(2, "unrelated")
    extra = [note(6, "billing", "sunset")]
    assert complementary_note(QUERY, selected, extra, paths(selected + extra)) is None


@pytest.mark.parametrize("problem", ["ambiguous", "title-only", "missing-hash"])
def test_only_one_verified_vector_candidate_can_win(problem):
    selected = shortlist()
    extra = [note(6, "billing", "sunset")]
    if problem == "ambiguous":
        extra.append(note(7, "billing", "sunset date"))
    if problem == "missing-hash":
        extra[0].payload.pop("hash")
    dense = paths(selected) if problem == "title-only" else paths(selected + extra)
    assert complementary_note(QUERY, selected, extra, dense) is None
