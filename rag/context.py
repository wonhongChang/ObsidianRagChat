import re
from dataclasses import dataclass, field, replace
from functools import lru_cache

import tiktoken


MAX_EVIDENCE_TOKENS = 2600  # Five 512-token passages plus separators.
MAX_NOTE_TOKENS = 4000
MULTI_HIT_NEIGHBOR_TOKENS = 256
MAX_SUPPLEMENT_TOKENS = 128
MAX_STRUCTURED_TOKENS = 512


@dataclass(frozen=True)
class EvidenceSpan:
    """Known passage offsets in the sent body, not in the original file."""
    start: int
    end: int
    chunk_id: str | None = field(default=None, repr=False)
    excerpt_id: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SentEvidence:
    """Request-local evidence, separate from the public source preview."""
    source_id: int
    text: str = field(repr=False)
    truncated: bool = False
    path: str | None = field(default=None, repr=False)
    document_hash: str | None = field(default=None, repr=False)
    chunk_version: int | str | None = None
    spans: tuple[EvidenceSpan, ...] = ()

    def prefix(self, text: str) -> "SentEvidence":
        spans = tuple(replace(s, end=min(s.end, len(text))) for s in self.spans if s.start < len(text))
        return replace(self, text=text, truncated=True, spans=spans)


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


def _without_evidence(parent: str, text: str, *, nearby: bool = False) -> tuple[str, bool]:
    match = _passage_match(parent, text)
    if match:
        before = parent[:match.start()].rstrip("\r\n")
        after = parent[match.end():].lstrip("\r\n")
        clipped = False
        if nearby and before:
            # Preserve the end of the preceding passage, not its distant beginning.
            # Reserve room for qualifications immediately after the match.
            enc = _encoding()
            cap = MULTI_HIT_NEIGHBOR_TOKENS
            left = max(cap // 2, cap - len(enc.encode(after)) - 2)
            tokens = enc.encode(before)
            clipped = len(tokens) > left
            before = enc.decode(tokens[-left:], errors="ignore")
        return "\n\n".join(part for part in (before, after) if part), clipped
    # Older payloads can begin with the matched sentence followed by prose.
    if text.endswith((".", "!", "?", "。", "！", "？")) and parent.startswith(text + " "):
        return parent[len(text):].lstrip(), False
    return parent, False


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
    return render_note(payload, include_supplement=include_supplement, include_structured=include_structured).text


def render_note(payload: dict, *, source_id: int = 0, include_supplement: bool = True,
                include_structured: bool = True) -> SentEvidence:
    chunk = (payload.get("chunk_text") or "").strip()
    parent = (payload.get("parent_text") or payload.get("text") or "").strip()
    retrieved = payload.get("retrieved_chunks") or []
    spans = []
    clipped = False
    if retrieved:
        unique = {}
        for item in retrieved:
            text = item.get("text", "").strip()
            if text:
                unique.setdefault(text, item.get("id"))
        pieces = list(unique)
        # Remove secondary hits first so they don't spend the neighbor budget.
        for text in pieces[1:]:
            parent, _ = _without_evidence(parent, text)
        if pieces:
            parent, clipped = _without_evidence(parent, pieces[0], nearby=len(pieces) > 1)
        joined = "\n\n".join(pieces)
        evidence = truncate_tokens(joined, MAX_EVIDENCE_TOKENS)
        parent = parent.strip()
        if len(pieces) > 1:
            nearby = truncate_tokens(parent, MULTI_HIT_NEIGHBOR_TOKENS)
            clipped |= nearby != parent
            parent = nearby
        body = "\n\n".join(part for part in (evidence, parent) if part)
        context = truncate_tokens(body, MAX_NOTE_TOKENS)
        clipped |= evidence != joined or context != body
        # Only the leading retrieved passages carry IDs. Neighbors and optional
        # passages remain document-level; ES snippet IDs are query-local.
        if source_id:
            limit = min(len(evidence), len(context))
            offset = 0
            lexical = payload.get("retrieval_method") == "lexical"
            for text, key in unique.items():
                if offset >= limit:
                    break
                if key is not None:
                    spans.append(EvidenceSpan(offset, min(offset + len(text), limit),
                                              chunk_id=None if lexical else str(key),
                                              excerpt_id=str(key) if lexical else None))
                offset += len(text) + 2
        for key, include in (("supplement", include_supplement), ("structured_evidence", include_structured)):
            if payload.get(key):
                if include:
                    context += "\n\n" + payload[key]
                else:
                    clipped = True
    elif chunk:
        parent, _ = _without_evidence(parent, chunk)
        context = "\n\n".join(part for part in (chunk, parent) if part)
    else:
        context = parent
    return SentEvidence(source_id, context, clipped, payload.get("path"), payload.get("hash"),
                        payload.get("chunk_version"), tuple(spans))
