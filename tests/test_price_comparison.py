import pytest

from rag.context import SentEvidence
from rag.price_comparison import Comparison, Offer, is_price_question, render, simple_quotes


def pair(rate="$16", once="$8", other="$23", count=2):
    return Comparison(status="comparable", quantity=count, offers=[
        Offer(name="North", source=2, rate=rate, once=once),
        Offer(name="South", source=1, rate=other, once=None),
    ])


def test_cost_is_computed_before_the_decision_regardless_of_source_order():
    query = "For two nights, which is cheaper?"
    notes = {2: "North: $16 a night plus an $8 setup charge once per booking.", 1: "South: $23 per night."}
    fields = pair("$16 a night", "$8 setup charge once per booking", "$23 per night")
    assert is_price_question(query)
    for _ in range(2):
        answer = render(fields, notes, {}, query, "en")
        assert "North: $16 × 2 + $8 = $40 [노트 2]" in answer
        assert "South: $23 × 2 = $46 [노트 1]" in answer
        assert answer.count("cheaper") == 1 and answer.endswith("North is cheaper by $6.")
        fields.offers.reverse()


@pytest.mark.parametrize("language,query,fields,expected", [
    ("en", "For a three-day booking, which costs less?", pair("$2.10", "$0.31", "$2.20", 3), "South is cheaper by $0.01."),
    ("ko", "3박이면 어디가 더 싸?", pair("2,000원", "900원", "2,300원", 3), "총액이 같아요."),
    ("ja", "2日間ならどっちが安い？", pair("800円", None, "950円"), "Northのほうが300円安くなります。"),
    ("en", "Four of us: any price difference between the two ticket sites?", pair("$11", "$4", "$12", 4), "Both totals are equal."),
])
def test_localized_price_and_ties(language, query, fields, expected):
    north, south = fields.offers
    notes = {2: f"North {north.rate} per day + {north.once or ''}", 1: f"South {south.rate} per day"}
    assert is_price_question(query)
    assert render(fields, notes, {}, query, language).endswith(expected)


def test_price_failures_never_guess_a_winner():
    notes = {2: "North $16 a night +$8 setup fee.", 1: "South $23 per night."}
    for wrong in (pair("$1"), pair("$16", None), pair("$16", "$8", "$22"), pair(count=1),
                  pair("$8 setup fee", "$16 a night"), pair("$8", "$16"), pair(count=9)):
        assert "cheaper" not in render(wrong, notes, {}, "For two nights", "en")
    for field, value in (("source", 1), ("source", 8), ("name", "Unknown"), ("name", "[link](x)")):
        fields = pair()
        setattr(fields.offers[0], field, value)
        assert "cheaper" not in render(fields, notes, {}, "For two nights", "en")
    assert "cheaper" not in render(pair(), {**notes, 1: "South $23 total"}, {}, "two nights", "en")
    assert "exchange rate" in render(pair(other="€23"), {**notes, 1: "South €23 per night"}, {}, "two nights", "en")


def test_out_of_scope_keeps_the_regular_answer_path():
    for query in ("How much was it?", "#cheaper Which one did I like?", "Why is A cheaper than B?",
                  "비용이 얼마야?", "どちらが安全？"):
        assert not is_price_question(query)
    a = SentEvidence(1, "Tea $15")
    assert not simple_quotes([a, SentEvidence(2, "Milk $12"), SentEvidence(3, "Juice $20")])
    for b in (SentEvidence(2, "Cake $16 if booked early"), SentEvidence(2, "Cake $17", truncated=True)):
        assert not simple_quotes([a, b])


def test_quote_selection_requires_a_unique_pair_not_the_first_two_prices():
    notes = [SentEvidence(1, "Snack $2"), SentEvidence(2, "North pottery $8 per session"),
             SentEvidence(3, "Stamps $7"), SentEvidence(4, "Other classes"),
             SentEvidence(5, "South pottery $9 per session")]
    assert set(simple_quotes(notes, "Which pottery class is cheaper?")) == {2, 5}
    assert not simple_quotes(notes, "Which is cheaper?")
    extra = SentEvidence(6, "East pottery $6 per session")
    assert not simple_quotes([*notes, extra], "Which pottery class is cheaper?")
    for other in ("South pottery $2 per day", "South pottery $9 per session if booked early",
                  "South pottery $7 per session or $8 per session"):
        assert not simple_quotes([*notes[:-1], SentEvidence(5, other)], "Which pottery class is cheaper?")


@pytest.mark.parametrize("query,lang,rate,other,expected", [
    ("사흘 동안 어느 쪽이 더 싸?", "ko", "하루 이용료가 800원", "하루에 900원", "300원 더 저렴해요."),
    ("3本ならどっちがお得？", "ja", "1本800円", "1本900円", "300円安くなります。"),
    ("What's the better deal for three small boxes?", "en", "$800 a box", "$900 per box", "by $300."),
])
def test_rate_cues_and_question_quantity_must_both_match(query, lang, rate, other, expected):
    assert is_price_question(query)
    quotes = {2: "North " + rate, 1: "South " + other}
    assert render(pair(rate, None, other, 3), quotes, {}, query, lang).endswith(expected)
    assert expected not in render(pair(rate, None, other, 2), quotes, {}, query, lang)


def test_paraphrased_units_do_not_override_the_original_amount_or_rate_role():
    notes = {2: "North $2.60 a packet.", 1: "South $3.10 per packet."}
    fields = pair("$2.60 per packet", None, "$3.10", 15)
    q = "Where's the better deal for 15 packets?"
    assert render(fields, notes, {}, q, "en").endswith("North is cheaper by $7.50.")
    for wrong in ("$2.60 per packet and $1", "$2.6", "$2.61"):
        fields.offers[0].rate = wrong
        assert "cheaper" not in render(fields, notes, {}, q, "en")


def test_currency_particle_is_not_a_magnitude_and_scaled_fees_are_not_silently_dropped():
    query = "2개 사면 어디가 더 싸?"
    notes = {2: "North 개당 1,000원, 배송비 500원만 추가", 1: "South 개당 1,200원"}
    assert render(pair("1,000원", "500원", "1,200원"), notes, {}, query, "ko").endswith("South 쪽이 100원 더 저렴해요.")
    assert "저렴" not in render(pair("1,000원", None, "1,200원"), notes, {}, query, "ko")
    for fee in ("1만원", "₩1천", "￥1万"):
        assert not simple_quotes([SentEvidence(1, notes[1]), SentEvidence(2, "개당 1,000원 + " + fee)], query)


def test_four_sellers_keep_original_citations_and_all_tied_winners():
    query = "Rank the four shops by total cost for 2 trays, highest to lowest."
    evidence = [SentEvidence(1, "Paint $7"), SentEvidence(2, "Ash trays $10.25 each plus $1 once"),
                SentEvidence(3, "Beech trays $11 each"), SentEvidence(4, "Elm trays $10.75 each"),
                SentEvidence(5, "Oak trays $12 each")]
    assert is_price_question(query)
    quotes = simple_quotes(evidence, query)
    assert set(quotes) == {2, 3, 4, 5}
    offers = [Offer(name=name, source=i, rate=rate, once=fee) for i, name, rate, fee in (
        (2, "Ash", "$10.25", "$1"), (3, "Beech", "$11", None),
        (4, "Elm", "$10.75", None), (5, "Oak", "$12", None))]
    group = Comparison(status="comparable", quantity=2, offers=offers)
    answer = render(group, quotes, {}, query, "en")
    assert answer.index("Oak:") < answer.index("Beech:") < answer.index("Ash:")
    assert "$10.25 × 2 + $1 = $21.50 [노트 2]" in answer
    assert answer.endswith("Lowest total: Ash, Elm")
    for invalid in (offers[:-1], offers[:3] + [offers[0]], [offers[0].model_copy(update={"once": None}), *offers[1:]]):
        group.offers = invalid
        assert "Lowest total" not in render(group, quotes, {}, query, "en")


def test_ranking_will_not_publish_a_partial_or_incompatible_group():
    query = "Which of the three shops is cheapest for 4 trays?"
    notes = [SentEvidence(1, "North trays $2 each"), SentEvidence(2, "South trays $3 each")]
    assert not simple_quotes(notes, query)
    for last in (SentEvidence(3, "West trays $4 each", truncated=True),
                 SentEvidence(3, "West trays $4 each, delivery TBD"),
                 SentEvidence(3, "West trays €4 each"),
                 SentEvidence(3, "West trays $4 each unless buying in bulk")):
        assert not simple_quotes([*notes, last], query)


@pytest.mark.parametrize("query,lang,unit,rate,expected", [
    ("세 곳 중 4시간 대관 총액이 싼 순서대로 알려줘", "ko", "원", "시간당 ", "최저가: Elm"),
    ("3社で4台を借りるときの安い順は？", "ja", "円", "1台", "最安: Elm"),
])
def test_seller_count_is_not_a_multiplier(query, lang, unit, rate, expected):
    offers = [Offer(name=name, source=i, rate=str(n)+unit, once=None)
              for i, (name, n) in enumerate([("Oak", 300), ("Elm", 100), ("Ash", 200)], 3)]
    notes = [SentEvidence(o.source, f"{o.name} {rate}{o.rate}") for o in offers]
    assert is_price_question(query)
    group = Comparison(status="comparable", quantity=4, offers=offers)
    answer = render(group, simple_quotes(notes, query), {}, query, lang)
    assert answer.index("Elm:") < answer.index("Ash:") < answer.index("Oak:")
    assert answer.endswith(expected)
