import re
from functools import lru_cache

import tiktoken


MAX_EVIDENCE_TOKENS = 2600  # Five 512-token passages plus separators.
MAX_NOTE_TOKENS = 4000
MULTI_HIT_NEIGHBOR_TOKENS = 256
MAX_SUPPLEMENT_TOKENS = 128
MAX_STRUCTURED_TOKENS = 512


@lru_cache(maxsize=1)
def _encoding():
    return tiktoken.get_encoding("o200k_base")


def truncate_tokens(text: str, budget: int) -> str:
    """Return a complete Unicode prefix; a token can end inside a UTF-8 character."""
    encoding = _encoding()
    tokens = encoding.encode(text)
    while len(tokens) > budget > 0:
        # Only the final character can be incomplete. Recheck after retokenization.
        text = encoding.decode(tokens[:budget], errors="ignore")
        tokens = encoding.encode(text)
    return text if budget > 0 else ""


def _passage_match(parent: str, text: str):
    # A matching substring may be part of another fact, e.g. "10" in "100 days".
    return re.search(r"^" + re.escape(text) + r"(?=\r?$)", parent, flags=re.MULTILINE)


def _without_evidence(parent: str, text: str, *, nearby: bool = False) -> str:
    match = _passage_match(parent, text)
    if match:
        before = parent[:match.start()].rstrip("\r\n")
        after = parent[match.end():].lstrip("\r\n")
        if nearby and before:
            # Preserve the end of the preceding passage, not its distant beginning.
            # Reserve room for qualifications immediately after the match.
            enc = _encoding()
            cap = MULTI_HIT_NEIGHBOR_TOKENS
            left = max(cap // 2, cap - len(enc.encode(after)) - 2)
            before = enc.decode(enc.encode(before)[-left:], errors="ignore")
        return "\n\n".join(part for part in (before, after) if part)
    # Older payloads can begin with the matched sentence followed by prose.
    if text.endswith((".", "!", "?", "。", "！", "？")) and parent.startswith(text + " "):
        return parent[len(text):].lstrip()
    return parent


def fits_supplement(payload: dict, text: str, *, limit=MAX_SUPPLEMENT_TOKENS) -> bool:
    """Only use spare space. A partial exception can reverse the original meaning."""
    suffix = "\n\n" + text
    enc = _encoding()
    if any(token in text for token in enc.special_tokens_set) or len(enc.encode(suffix)) > limit:
        return False
    # Account for earlier optional passages as well as the main evidence.
    base = note_context(payload)
    return not _passage_match(base, text) and len(enc.encode(base + suffix)) <= MAX_EVIDENCE_TOKENS


def note_context(payload: dict, *, include_supplement: bool = True, include_structured: bool = True) -> str:
    """Keep the retrieved evidence first, including for older indexed payloads."""
    chunk = (payload.get("chunk_text") or "").strip()
    parent = (payload.get("parent_text") or payload.get("text") or "").strip()
    retrieved = payload.get("retrieved_chunks") or []
    if retrieved:
        pieces = []
        seen = set()
        for item in retrieved:
            text = item.get("text", "").strip()
            key = text
            if text and key not in seen:
                seen.add(key)
                pieces.append(text)
        # Remove secondary hits first so they don't spend the neighbor budget.
        for text in pieces[1:]:
            parent = _without_evidence(parent, text)
        if pieces:
            parent = _without_evidence(parent, pieces[0], nearby=len(pieces) > 1)
        evidence = truncate_tokens("\n\n".join(pieces), MAX_EVIDENCE_TOKENS)
        parent = parent.strip()
        if len(pieces) > 1:
            parent = truncate_tokens(parent, MULTI_HIT_NEIGHBOR_TOKENS)
        context = truncate_tokens("\n\n".join(part for part in (evidence, parent) if part), MAX_NOTE_TOKENS)
        if include_supplement and payload.get("supplement"):
            context += "\n\n" + payload["supplement"]
        if include_structured and payload.get("structured_evidence"):
            context += "\n\n" + payload["structured_evidence"]
        return context
    if not chunk:
        return parent
    parent = _without_evidence(parent, chunk)
    return "\n\n".join(part for part in (chunk, parent) if part)
