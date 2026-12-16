"""Decide whether a question needs this conversation's history. No shared state."""

import re


_REFERENCE = re.compile(
    r"^(?:그|그것|이것|저것|그거|이거|그게|이게|저게|그건|이건|저건|해당)"
    r"(?:\s|을|를|이|가|은|는|에|의|도|만|로|랑|까지|[?？]|$)"
    r"|^(?:더 자세히|예시를 들어|다시 설명|それ|これ|あれ|その|この|あの|もう一度|もっと詳しく)"
    r"|\b(?:it|that|this|these|those|them|its|their)\b"
    r"|^(?:tell me more|explain again|why[?？]?$)",
    re.IGNORECASE,
)
_SUBJECT = re.compile(r"^[가-힣a-zA-Z ]{3,}(?:에\s*대해서|에\s*관해서|[를을]\s*알려|[를을]\s*설명|란\?|는\s*뭐)")
_INTERROGATIVE = re.compile(
    r"^(?:무엇|뭐|어디|왜|언제|누구|어떻게|どこ|何|なぜ|いつ|誰|どう|what|where|why|when|who|how)\s", re.I,
)
_TOPIC = re.compile(
    r"정의|개념|의미|뜻|역사|특징|차이|비교|장점|단점|定義|概念|意味|歴史|特徴|違い|比較"
    r"|\b(?:definition|concept|meaning|history|features?|differences?|comparison|advantages?|disadvantages?)\b",
    re.IGNORECASE,
)


def _repeats_opening_topic(query: str, first) -> bool:
    # The opening user turn is standalone. Later turns can themselves be follow-ups;
    # a truncated window starting with an assistant has no known opening question.
    role = first.get("role") if isinstance(first, dict) else first.role
    if role != "user":
        return False
    content = first.get("content", "") if isinstance(first, dict) else first.content
    opening = re.sub(r"^(?:#\w+\s+)+", "", content.strip()).casefold()
    current = query.casefold()
    return bool(opening and current) and (
        opening == current or current.startswith(opening + " ") or opening.startswith(current + " ")
    )


def is_independent_question(query: str, history: list | None) -> bool:
    """Use the current request only. If the topic is unclear, keep the history."""
    if not history:
        return True

    text = query.strip()
    if re.match(r"#\w+", text):
        return True
    if _REFERENCE.search(text):
        return False
    if re.search(r"\w+\.(?:md|py|js|ts|txt|json|yml|yaml)", text, re.I):
        return True
    if _SUBJECT.match(text) or _INTERROGATIVE.match(text) or _TOPIC.search(text):
        return True
    return len(text.split()) >= 15 or _repeats_opening_topic(text, history[0])
