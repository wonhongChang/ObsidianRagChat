"""Document-level ranking without discarding the retrieved supporting chunks."""
import heapq
import math
import re
from collections import defaultdict

from embed.chunker import is_tag_preamble
from rag.context import MAX_STRUCTURED_TOKENS, fits_supplement, note_context


MAX_CHUNKS_PER_DOCUMENT = 5
SUPPLEMENT_CANDIDATES = 5
RRF_K = 60
BODY_SLOT = 5
TITLE_STOPWORDS = set("""what which how when where why please tell give find note notes information
어떤 어떻게 무엇 알려 알려줘 알려주세요 정보 사용자 방법 방식 내용 노트 노트에서 노트의
내 그중 그중에서 그럼 그리고 각각 대해 대해서 있는 없는 정확한 실제
どの どう です ます について 教えて 教えてください""".split())
PASSAGE_STOPWORDS = TITLE_STOPWORDS | set(
    "with did does and are the for from was would can should that this".split()
)


def filename_keywords(query: str) -> set[str]:
    # Latin fragments such as "am" in "example" are not meaningful title matches.
    keywords = set(re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", query.casefold()))
    keywords = {word for word in keywords if len(word) >= 3}
    for word in re.findall(r"[가-힣ぁ-ヿ一-鿿㐀-䶿]{2,}", query):
        stem = re.sub(r"(?:으로|에서|은|는|을|를|의|이|가|와|과|로)$", "", word)
        if word in TITLE_STOPWORDS or stem in TITLE_STOPWORDS:
            continue
        keywords.add(word)
        for size in (2, 3):
            keywords.update(word[i:i + size] for i in range(len(word) - size + 1))
    return keywords - TITLE_STOPWORDS


def filename_match_score(query: str, filename: str) -> int:
    """Count covered title characters, not overlapping n-grams or Latin fragments."""
    return _title_score(filename_keywords(query), filename)


def _title_score(terms, filename):
    title = filename.casefold().removesuffix(".md")
    covered = set()
    for word in terms:
        if word not in title:
            continue
        pattern = re.escape(word)
        if word.isascii():
            pattern = rf"(?<![a-z0-9]){pattern}(?![a-z0-9])"
        for match in re.finditer(pattern, title):
            covered.update(range(match.start(), match.end()))
    return len(covered)


def path_match_score(query: str, path: str) -> int:
    """An explicitly named folder is a scope signal, not a mandatory filter."""
    return _folder_score(filename_keywords(query), path)


def _folder_score(terms, path):
    folders = set(path.replace("\\", "/").casefold().split("/")[:-1])
    return sum(len(folder) for folder in folders if len(folder) >= 3 and folder in terms)


def _passage_support(hits):
    """Break title ties with at most two distinct hits from one document generation."""
    if not hits:
        return {}
    floor = min(hit.score for hit in hits)
    best = {}
    support = {}
    # Dense hits arrive in score order. A missing runner-up gets the cutoff
    # score, so a single strong match can still beat two weak ones.
    for hit in hits:
        p = hit.payload
        path = p.get("path")
        text = (p.get("chunk_text") or "").strip()
        if not text or not path or path in support:
            continue
        top = best.setdefault(path, hit)
        if (text != top.payload["chunk_text"].strip()
                and _same_generation(top.payload, p)):
            support[path] = top.score + hit.score
    return {path: support.get(path, hit.score + floor) for path, hit in best.items()}


def rank_title_paths(terms, candidates, dense_paths, dense_hits=()):
    """Keep only the best 50 while consuming all matching metadata pages."""
    dense_order = {path: rank for rank, path in enumerate(dense_paths)}
    support = _passage_support(dense_hits)

    def matches():
        for doc in candidates:
            path = doc["path"]
            score = _title_score(terms, doc["filename"]) + _folder_score(terms, path)
            if score:
                yield (-score, -support.get(path, -math.inf),
                       dense_order.get(path, len(dense_order)), path)

    return [entry[-1] for entry in heapq.nsmallest(50, matches())]


def is_preamble_hit(point):
    # Earlier indexes can give many files the same high-scoring tag-only opening.
    # Don't hide a note whose only content is its tags.
    p = point.payload or {}
    return (p.get("chunk_index") == 0 and (p.get("chunk_count") or 0) > 1
            and is_tag_preamble(p.get("chunk_text") or ""))


def _same_generation(a, b):
    return all(a.get(key) == b.get(key) for key in ("path", "hash", "chunk_version"))


def collect_evidence(best, chunks, existing=()):
    """Append only same-generation passages, retaining the original ranking evidence."""
    source = best.payload or {}
    evidence = list(existing)
    seen = {item["text"] for item in evidence}
    for chunk in chunks:
        if len(evidence) >= MAX_CHUNKS_PER_DOCUMENT:
            break
        payload = chunk.payload or {}
        if not _same_generation(payload, source):
            continue
        text = (payload.get("chunk_text") or "").strip()
        if text and text not in seen:
            seen.add(text)
            evidence.append({
                "id": str(chunk.id), "text": text,
                "section": payload.get("section", ""), "score": float(chunk.score),
            })
    return evidence


def _passage_terms(text):
    return set(re.findall(r"[a-z0-9]{3,}|[가-힣ぁ-ヿ一-鿿]{2,}", text.casefold())) - PASSAGE_STOPWORDS


def supplement_evidence(query, documents, dense_hits):
    """Add at most one short, structurally related match from the original dense ranking."""
    terms = _passage_terms(re.sub(r"#\w+|\w+\s*태그", " ", query))
    if len(terms) < 2:
        return
    selected = {}
    for doc in documents:
        p = doc.payload
        if (p.get("path") and p.get("hash") and p.get("chunk_version") is not None
                and len(p["retrieved_chunks"]) == MAX_CHUNKS_PER_DOCUMENT):
            selected[p["path"]] = p
    if not selected:
        return
    seen = defaultdict(set)
    adjacent = defaultdict(set)
    # Dense hits are already sorted across notes. The first eligible passage wins.
    for hit in dense_hits:
        candidate = hit.payload or {}
        path = candidate.get("path")
        source = selected.get(path)
        if not source or not _same_generation(source, candidate):
            continue
        texts = seen[path]
        if len(texts) >= MAX_CHUNKS_PER_DOCUMENT + SUPPLEMENT_CANDIDATES:
            continue
        text = (candidate.get("chunk_text") or "").strip()
        if not text or text in texts:
            continue
        texts.add(text)
        index = candidate.get("chunk_index")
        if len(texts) <= MAX_CHUNKS_PER_DOCUMENT:
            if isinstance(index, int):
                adjacent[path].update((index - 1, index + 1))
            continue
        if len(terms & _passage_terms(text)) < 2:
            continue
        if index not in adjacent[path] and len(terms & _passage_terms(candidate.get("section") or "")) < 2:
            continue
        if fits_supplement(source, text):
            source["supplement"] = text
            return


_FUNCTION_QUERY = re.compile(r"\b(?:functions?|defaults?|arguments?)\b|함수|기본값?|인자|関数|デフォルト|引数")
_KEY_QUERY = re.compile(r"\b(?:parameters?|options?|keys?)\b|매개변수|파라미터|옵션|키 구성|パラメータ|オプション|キー")
_SIGNATURE = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)\s*\([^)\n]*=", re.MULTILINE)
_DEFINITION = re.compile(r"^\s*[-*+]\s+`(\w+)`\s*[:：]", re.MULTILINE)
_TABLE_RULE = re.compile(r"^\s*\|(?:[ \t]*:?-{3,}:?[ \t]*\|){2,}\s*$", re.MULTILINE)


def _structured_match(text, terms, primary, *, functions, keys):
    # A declaration has to name the requested subject, not just mention it in its body.
    if functions and any(terms.intersection(name.split("_")) for name in _SIGNATURE.findall(text)):
        return True
    if keys:
        fields = set(_DEFINITION.findall(text))
        if len(fields) >= 3:
            known = set(re.findall(r"\w+", primary))
            if len(fields & known) >= 2 and fields - known:
                return True
    # An existing topic can be described in prose while its value only appears in a table.
    rule = _TABLE_RULE.search(text)
    if rule:
        anchors = terms & _passage_terms(primary)
        for line in text[rule.end():].strip().splitlines():
            if not line.lstrip().startswith("|"):
                break
            if anchors & _passage_terms(line.split("|", 2)[1]):
                return True
    return False


def add_structured_evidence(query, documents, dense_hits):
    """Use one unused structured hit, without another search or a change to document ranks."""
    query = re.sub(r"#\w+|\w+\s*태그", " ", query).casefold()
    terms = {word for word in _passage_terms(query) if len(word) >= 4 and not word.isdigit()}
    keys = bool(_KEY_QUERY.search(query))
    functions = bool(_FUNCTION_QUERY.search(query))
    if not terms and not keys:
        return
    selected = {}
    for doc in documents:
        p = doc.payload
        if (p.get("path") and p.get("hash") and p.get("chunk_version") is not None
                and len(p.get("retrieved_chunks", ())) == MAX_CHUNKS_PER_DOCUMENT):
            selected[p["path"]] = p
    contexts = {}
    for hit in dense_hits:
        candidate = hit.payload or {}
        path = candidate.get("path")
        source = selected.get(path)
        if not source or not _same_generation(source, candidate):
            continue
        text = (candidate.get("chunk_text") or "").strip()
        if not (("|" in text) or (functions and "def " in text) or (keys and "`" in text)):
            continue
        if any(text == item["text"] for item in source["retrieved_chunks"]):
            continue
        if path not in contexts:
            contexts[path] = note_context(source).casefold()
        if (_structured_match(text.casefold(), terms, contexts[path], functions=functions, keys=keys)
                and fits_supplement(source, text, limit=MAX_STRUCTURED_TOKENS)):
            source["structured_evidence"] = text
            return


def group_evidence(points, limit: int):
    """Keep vector scores and bounded, distinct evidence per document."""
    groups = defaultdict(list)
    for point in points:
        payload = point.payload or {}
        groups[payload.get("path") or str(point.id)].append(point)

    documents = []
    for chunks in groups.values():
        chunks.sort(key=lambda point: point.score, reverse=True)
        best = chunks[0]
        best_payload = best.payload or {}
        payload = dict(best_payload)
        payload.pop("supplement", None)  # Query-specific evidence never comes from the index.
        payload.pop("structured_evidence", None)
        payload["retrieved_chunks"] = collect_evidence(best, chunks)
        documents.append(best.model_copy(update={"payload": payload}))

    return sorted(documents, key=lambda point: point.score, reverse=True)[:limit]


def fuse_document_ranks(points, dense_paths, title_paths, limit: int, *,
                        body_leader: tuple[str, str] | None = None):
    """Fuse independent ranks; exact content copies receive only one vote per list."""
    documents = group_evidence(points, len(points))
    canonical = {}
    owners = {}
    representatives = {}
    for document in documents:
        path = document.payload.get("path") or str(document.id)
        digest = document.payload.get("hash")
        identity = ("hash", digest) if digest else ("path", path)
        owner = owners.setdefault(identity, path)
        canonical[path] = owner
        representatives.setdefault(owner, document)

    scores = defaultdict(float)
    for ranking in (dense_paths, title_paths):
        unique = list(dict.fromkeys(canonical[path] for path in ranking if path in canonical))
        for rank, path in enumerate(unique, 1):
            scores[path] += 1 / (RRF_K + rank)

    ranked = sorted(scores, key=lambda path: (-scores[path], -representatives[path].score, path))
    # Only promote an existing dense candidate from the same index generation.
    # Keep the first four results and both original scores intact.
    if body_leader and limit >= BODY_SLOT:
        path, digest = body_leader
        owner = canonical.get(path)
        if (digest and path in dense_paths and owner in ranked[BODY_SLOT:]
                and representatives[owner].payload.get("hash") == digest):
            ranked.remove(owner)
            ranked.insert(BODY_SLOT - 1, owner)

    results = []
    for path in ranked[:limit]:
        document = representatives[path]
        payload = dict(document.payload)
        payload["retrieval_score"] = scores[path]
        payload["equivalent_paths"] = [p for p, owner in canonical.items() if owner == path and p != path]
        results.append(document.model_copy(update={"payload": payload}))
    return results
