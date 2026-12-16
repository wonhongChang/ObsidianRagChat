"""Conservative last-slot selection for explicit comparisons."""
import re
from typing import NamedTuple

from rag.retrieval import _passage_terms, _same_generation, is_preamble_hit


_INTENT = re.compile(
    r"비교(?!적)|차이|각각|両方|どちら|それぞれ|比較|違[いう]|比べ|"
    r"\b(?:vs|versus|both|each|compar(?:e|ing|ison)|differences?|differ)\b", re.I
)
_GENERIC = set("""both each compare comparing comparison difference differences different between
versus than differ 비교해 차이를 비교 차이 비교해서 両方 比較 違い それぞれ""".split())
_SCOPES = {
    name: re.compile(rf"(?<![a-z0-9])(?:{latin})(?![a-z0-9])|{local}", re.I)
    for name, latin, local in [
        ("prod", "prod|production", "운영|本番"),
        ("stage", "stage|staging", "스테이징|ステージング"),
        ("draft", "proposal|proposed|draft", "제안|초안|提案|草案"),
        ("dev", "dev|development", "개발|開発"),
        ("test", "test|testing", "테스트|テスト"),
    ]
}
_CONTEXT_WORDS = set("environment environments value values setting settings config configuration same version default defaults".split())
_VERSION = re.compile(
    r"(?<![\d.])\d+(?:\.\d+)+(?!\d|\.\d|\s*(?:초|秒|밀리초|ミリ秒|%|(?:ms|s|mm|cm|kg|mg|g|m|N)(?![a-z])))",
    re.I,
)
_MIN_RELATIVE_SCORE = .90


_DEFAULT = re.compile(r"\bdefaults?\b|기본값|기본 설정|初期値|既定値|デフォルト", re.I)
# Do not promote an old or overridden value into a current default. This
# applies to the optional lookup only, never to ranking or the source text.
_DEFAULT_CAVEAT = re.compile(
    r"\b(?:no longer|not|never|previous(?:ly)?|former(?:ly)?|old|instead of|rather than|"
    r"from (?:its |the |a )?defaults?|overrid(?:e|den))\b|"
    r"이전|기존|과거|더 이상|대신|아닌|(?:旧|以前の|従来の|変更前の)|ではなく|の代わりに", re.I,
)
_ENVIRONMENT = {"prod": "production", "stage": "staging", "test": "test", "dev": "development"}
_NON_VALUE = re.compile(
    r"\b(?:excluded?|deprecated|superseded|obsolete|measured|observed|placeholder)\b|"
    r"\b(?:not|non)[- ](?:a |the )?(?:defaults?|production|staging|test|development)\b|"
    r"제외|폐기|실측|관측값|대상 아님|기본값[이은]?\s*아[님니]|対象外|除外|廃止|実測|測定値|初期値ではな", re.I,
)
_NUMBER = re.compile(r"(?<![a-zA-Z0-9])\d+(?:\.\d+)?")
_QUANTITY = re.compile(r"(?<![a-zA-Z0-9])\d+(?:\.\d+)?\s*([a-zA-Z%]+|밀리초|ミリ秒|초|秒)")
_ALIAS = re.compile(
    r"(?:^|[.,;:]\s*)([a-z][a-z0-9_-]*(?: [a-z0-9_-]+){0,4}) "
    r"is (?:an? alias|the (?:[a-z]+ )?name) for ([a-z][a-z0-9_-]*)\b", re.I | re.M,
)


def is_comparison(query):
    return bool(_INTENT.search(query))


def _scopes(text):
    return {name for name, pattern in _SCOPES.items() if pattern.search(text)}


def _unit(value):
    return {"초": "s", "秒": "s", "밀리초": "ms", "ミリ秒": "ms"}.get(value, value)


def _passages(doc):
    body = "\n".join(hit["text"] for hit in doc.payload["retrieved_chunks"])
    return re.sub(r"#\w+", " ", body)


def _positive_text(body):
    return "\n".join(line for line in body.splitlines() if not _NON_VALUE.search(line))


def _query_terms(text):
    return _passage_terms(text) - _GENERIC - _CONTEXT_WORDS


def _identifiers(terms):
    return {t for t in terms if t.isascii() and not t.isdigit() and not _scopes(t)}


class _Field(NamedTuple):
    number: int
    side: str
    key: str
    names: set[str]
    unit: str
    value: str
    line: str


def _anchor_fields(bodies, identifiers, anchor):
    """Only trust units and explicitly defined names in an anchored note."""
    for number, body in enumerate(bodies, 1):
        if anchor not in _scopes(body):
            continue
        aliases = [(name.casefold(), key.casefold()) for name, key in _ALIAS.findall(body)]
        for line in re.split(r"\n|(?<=[.!?。])\s+", body):
            if _scopes(line) != {anchor}:
                continue
            keys = identifiers & _passage_terms(line)
            amounts = list(_QUANTITY.finditer(line))
            if len(amounts) != 1 or len(keys) != 1:
                continue
            key = next(iter(keys))
            names = {key} | {name for name, target in aliases if target == key}
            amount = amounts[0]
            yield _Field(number, anchor, key, names, _unit(amount[1]), amount[0], line)


def _scope_rows(body):
    for line in body.splitlines():
        if "|" in line:
            cells = [part.strip().strip("`") for part in line.strip().strip("|").split("|")]
            if _scopes(cells[0]):
                yield cells


def _table_match(body, missing, fields):
    """None means prose. A scoped table must pass on one row, never as prose."""
    rows = list(_scope_rows(body))
    if not rows:
        return None
    matches = []
    for cells in rows:
        if len(cells) != 3 or not _SCOPES[missing].fullmatch(cells[0]):
            continue
        key = cells[1].casefold()
        if any(k == key for k, _ in fields):
            amount = _QUANTITY.fullmatch(cells[2])
            matches.append(bool(amount and (key, _unit(amount[1])) in fields))
    return matches == [True]


def _direct_default(anchor):
    # A unit match suffices for ranking, but copying a numeric suffix into a
    # lookup would turn "-5", "1,200" or "at most 5" into different claims.
    before, _, after = anchor.line.partition(anchor.value)
    return re.search(
        rf"(?:{_DEFAULT.pattern}|(?<![a-z0-9]){re.escape(anchor.key)})"
        r"(?:\s+(?:value|setting))?(?:\s+(?:is|to)|[은는はが])?\s*[:=：]?\s*$",
        before, re.I,
    ) and re.fullmatch(r"\s*(?:이다|입니다|다|です|だ)?\s*[.。]?", after)


def default_evidence_index(query, bodies):
    """Link a scoped default to one corresponding table row in the supplied excerpts."""
    text = re.sub(r"#\w+|\w+\s*태그", " ", query)
    scopes = _scopes(text)
    if (text == query or not is_comparison(text) or not _DEFAULT.search(text)
            or len(scopes) != 2 or not scopes <= _ENVIRONMENT.keys() or _VERSION.search(text)):
        return ""
    terms = _identifiers(_query_terms(text))
    excerpts = [_positive_text(re.sub(r"#\w+", " ", body)) for body in bodies]
    anchors = [
        entry for side in scopes for entry in _anchor_fields(excerpts, terms, side)
        if _DEFAULT.search(entry.line)
    ]
    if len(anchors) != 1 or _DEFAULT_CAVEAT.search(anchors[0].line) or not _direct_default(anchors[0]):
        return ""
    anchor = anchors[0]
    other = next(iter(scopes - {anchor.side}))
    rows = []
    for number, body in enumerate(excerpts, 1):
        for cells in _scope_rows(body):
            if len(cells) < 2 or cells[1].casefold() not in anchor.names:
                continue
            if len(cells) != 3 or not _SCOPES[other].fullmatch(cells[0]):
                return ""
            rows.append((number, cells[1], cells[2]))
    if len(rows) != 1:
        return ""
    number, label, value = rows[0]
    amount = _QUANTITY.fullmatch(value)
    table = bodies[number - 1]
    # Only label a row as a default when the table itself is introduced as such.
    intro, _, _ = table.partition("|")
    if (number == anchor.number or not amount or _unit(amount[1]) != anchor.unit
            or not _DEFAULT.search(intro) or _NON_VALUE.search(intro) or _DEFAULT_CAVEAT.search(intro)):
        return ""
    # Do not promote inferred defaults from mixed releases or ambiguous aliases.
    if any(_VERSION.search(body) for body in bodies):
        return ""
    alias = label.casefold() != anchor.key
    if alias and any(name.casefold() == label.casefold() and key.casefold() != anchor.key
                     for body in excerpts for name, key in _ALIAS.findall(body)):
        return ""
    first = f"[노트 {anchor.number}]"
    field = next((w for w in re.findall(r"[a-zA-Z0-9]+", text) if w.casefold() == anchor.key), None)
    if not field:
        return ""
    mapped = f" (listed as {label})" if alias else ""
    return (
        f"Default lookup from the excerpts for {field}:\n"
        f"{_ENVIRONMENT[anchor.side]}: {anchor.value} {first}\n"
        f"{_ENVIRONMENT[other]}{mapped}: {value} [노트 {number}]" + (first if alias else "")
    )


def tagged_complement(query, selected, remaining):
    """Pair a shared identifier with two named scopes using only tag-filtered hits."""
    query = re.sub(r"#\w+|\w+\s*태그", " ", query)
    scopes = _scopes(query)
    last = selected[-1]
    if len(scopes) != 2 or not is_comparison(query) or last.payload.get("supplement"):
        return None
    terms = _query_terms(query)
    identifiers = _identifiers(terms)
    if not identifiers:
        return None
    versions = set(_VERSION.findall(query))

    def clues(text):
        return (terms & _passage_terms(text)) | (scopes & _scopes(text)) | versions.intersection(_VERSION.findall(text))

    def pairs(text):
        return {(s, key) for s in scopes & _scopes(text) for key in identifiers & _passage_terms(text)}

    earlier = [_passages(d) for d in selected[:-1]]
    tail = _passages(last)
    if clues(tail) - set().union(*(clues(text) for text in earlier)):
        return None
    # A translated setting can carry the only actual value despite no literal key.
    if scopes & _scopes(tail) and _NUMBER.search(_VERSION.sub(" ", tail)):
        return None
    positive = [_positive_text(text) for text in earlier]
    anchors = set().union(*(pairs(text) for text in positive))
    sides = {s for s, _ in anchors}
    if len(sides) != 1 or pairs(_positive_text(tail)):
        return None
    missing = next(iter(scopes - sides))
    fields = {(name, f.unit) for f in _anchor_fields(positive, identifiers, next(iter(sides))) for name in f.names}
    if any(_table_match(text, missing, fields) for text in positive):
        return None
    wanted = {key for _, key in anchors}
    winner = None
    for doc in remaining:
        if not (0 < doc.score and last.score > 0):
            continue
        if not all(doc.payload.get(k) for k in ("path", "hash", "chunk_version")):
            continue
        near = doc.score >= last.score * _MIN_RELATIVE_SCORE
        if not near and (not fields or not any("|" in h["text"] for h in doc.payload["retrieved_chunks"])):
            continue
        raw = _passages(doc)
        if "|" in raw and _NON_VALUE.search(raw.partition("|")[0]):
            continue
        body = _positive_text(raw)
        # A draft may name a future release while the other side is still deployed.
        if versions and "draft" not in scopes and set(_VERSION.findall(body)) - versions:
            continue
        row = _table_match(body, missing, fields)
        if row is None:
            if not near or _scopes(body) & scopes != {missing} or not _passage_terms(body) & wanted:
                continue
        elif not row:
            continue
        if doc.score >= last.score or winner is not None:
            return None
        winner = doc
    return winner


def complementary_note(query, selected, remaining, dense_paths):
    """Require a missing clue linked to the other topic, not just a longer note."""
    terms = _passage_terms(query) - _GENERIC
    if len(terms) < 3:
        return None

    def matches(doc):
        return [terms & _passage_terms(hit["text"]) for hit in doc.payload["retrieved_chunks"]]

    last = set().union(*matches(selected[-1]))
    earlier = [set().union(*matches(doc)) for doc in selected[:-1]]
    if not last or sum(last <= clues for clues in earlier) < 2:
        return None
    covered = set().union(*earlier)
    other = covered - last
    if not other or covered == terms:
        return None

    candidate = None
    for doc in remaining:
        if doc.payload.get("path") not in dense_paths or not doc.payload.get("hash"):
            continue
        passages = matches(doc)
        clues = set().union(*passages)
        if clues & other and clues - covered and sum(map(bool, passages)) >= 2:
            if candidate is not None:
                return None
            candidate = doc
    return candidate


def folder_subjects(query, selected, remaining):
    """Only split an explicit 'Folder에서 A와 B를 각각 ...' with a single shared folder."""
    if "\n" in query or "\r" in query:
        return None
    name, sep, rest = query.strip().partition("에서 ")
    if not sep or not name or len(name) > 100:
        return None
    phrase, sep, task = rest.partition(" 각각")
    if not sep or len(phrase) > 160 or not re.search(r"비교(?!적)|차이", task):
        return None
    # '과' can be part of a noun. Don't pay for an ambiguous split.
    if not phrase.endswith(("을", "를", "은", "는")) or re.search(r"(?:결과|성과|효과)\s", phrase):
        return None
    parts = re.split(r"[와과]\s+", phrase[:-1])
    if len(parts) != 2:
        return None
    left, right = map(str.strip, parts)
    if min(len(left), len(right)) < 2 or left.casefold() == right.casefold():
        return None

    def folder(doc):
        return (doc.payload.get("path") or "").replace("\\", "/").rpartition("/")[0]

    scope = folder(selected[0])
    if scope.rsplit("/", 1)[-1].casefold() != name.casefold() or any(folder(d) != scope for d in selected):
        return None
    scoped = {d.payload["path"]: d for d in selected + remaining if folder(d) == scope}
    if len(scoped) <= len(selected):
        return None
    return [left, right], scoped


def split_winner(responses, selected, scoped):
    """One subject must confirm an earlier result; the other must name an existing alternative."""
    if len(responses) != 2:
        return None
    winners = []
    for response in responses:
        hits = [hit for hit in response.points if not is_preamble_hit(hit)]
        if not hits or hits[0].score <= 0:
            return None
        top = hits[0]
        path = top.payload.get("path")
        doc = scoped.get(path)
        if not doc or not doc.payload.get("hash") or not _same_generation(doc.payload, top.payload):
            return None
        if any(h.score >= top.score and h.payload.get("path") != path for h in hits[1:]):
            return None
        winners.append(doc)
    earlier = {d.id for d in selected[:-1]}
    anchor, alternative = winners
    if alternative.id in earlier:
        anchor, alternative = alternative, anchor
    if anchor.id in earlier and alternative.id not in earlier and alternative.id != selected[-1].id:
        return alternative
    return None
