import hashlib
import re
from collections.abc import Iterator
from typing import NamedTuple

import tiktoken

MAX_CHUNK_TOKENS = 512
OVERLAP_TOKENS = 50
MIN_CHUNK_TOKENS = 30
CHUNK_VERSION = 3

_encoding = tiktoken.get_encoding("o200k_base")


def _count_tokens(text: str) -> int:
    return len(_encoding.encode(text))


def is_tag_preamble(text: str) -> bool:
    """A tag block can end with a Markdown thematic break before the first heading."""
    return bool(re.fullmatch(
        r"#\w+(?:\s+#\w+)*(?:\s*\n[ \t]*(?:-{3,}|\*{3,}|_{3,}))?", text.strip(),
    ))


def _sliding_window_split(text: str, max_tokens: int, overlap: int) -> list[str]:
    if not 0 <= overlap < max_tokens:
        raise ValueError("Require 0 <= overlap < max_tokens")
    tokens = _encoding.encode(text)
    if len(tokens) <= max_tokens:
        return [text]

    # Several tokens can point at the same Unicode character. Slice the original
    # string so neither end of a window can create a partial UTF-8 character.
    _, offsets = _encoding.decode_with_offsets(tokens)
    offsets.append(len(text))
    chunks = []
    start = 0
    while start < len(tokens):
        end = min(start + max_tokens, len(tokens))
        # A substring can tokenize differently once its neighbors are removed.
        while end > start and _count_tokens(text[offsets[start]:offsets[end]]) > max_tokens:
            end -= 1
        if offsets[end] == offsets[start]:
            raise ValueError("Token limit cannot fit a complete character")
        chunks.append(text[offsets[start]:offsets[end]])
        if end == len(tokens):
            break
        next_start = max(start + 1, end - overlap)
        while offsets[next_start] == offsets[start]:
            next_start += 1
        start = next_start
    return chunks


class _Section(NamedTuple):
    title: str
    body: str
    prefix: str = ""


def _group_sections(text: str, max_tokens: int) -> Iterator[_Section]:
    """Pack short siblings. Keep structural prefixes out of the embedding input."""
    prefixes = []
    pending = None
    pending_level = 0
    threshold = min(MIN_CHUNK_TOKENS, max_tokens)
    for i, section in enumerate(re.split(r'\n(?=#{1,3} )', text)):
        stripped = section.strip()
        if not stripped:
            continue
        heading = re.match(r"^(#{1,6})[ \t]+(.+)", section)
        title = heading.group(2).strip() if heading else ""
        level = len(heading.group(1)) if heading else 0
        size = _count_tokens(section)
        tag_block = i == 0 and is_tag_preamble(stripped)
        if tag_block or (size < threshold and heading and "\n" not in stripped):
            if pending:
                yield pending
                pending = None
            prefixes.append(stripped)
            continue

        # Preserve the original windows and whitespace of already searchable sections.
        body = stripped if size <= max_tokens else section
        current = _Section(title, body, "\n".join(prefixes))
        prefixes.clear()
        if pending:
            if level == pending_level and size < threshold:
                body = f"{pending.body}\n{current.body}"
                title = " / ".join(t for t in (pending.title, current.title) if t)
                current = _Section(title, body, pending.prefix)
                size = _count_tokens(body)
            else:
                yield pending
            pending = None
        if size < threshold:
            pending, pending_level = current, level
        else:
            yield current
    if pending:
        yield pending
    if prefixes:
        # A note made entirely of tags or headings still needs an index entry.
        yield _Section(prefixes[-1].lstrip("# "), "\n".join(prefixes))


def _chunk_by_headers(text: str, max_chunk_tokens: int) -> list[_Section]:
    # Infer headings before splitting: a window can start at a '#' mid-sentence.
    return [
        _Section(section.title, chunk, section.prefix if i == 0 else "")
        for section in _group_sections(text, max_chunk_tokens)
        for i, chunk in enumerate(_sliding_window_split(section.body, max_chunk_tokens, OVERLAP_TOKENS))
        if chunk.strip()
    ]


def chunk_document(doc: dict) -> list:
    """
    문서를 Qdrant 업로드용 청크 리스트로 변환.
    각 청크는 point_id가 포함된 dict.
    """
    raw_chunks = _chunk_by_headers(doc["text"], MAX_CHUNK_TOKENS)
    result = []
    for chunk_index, chunk in enumerate(raw_chunks):
        chunk_id_str = f"{doc['path']}::{doc['hash']}::chunk:v{CHUNK_VERSION}::{chunk_index}"
        point_id = int(hashlib.md5(chunk_id_str.encode()).hexdigest(), 16) % (2 ** 63)
        result.append({
            "path": doc["path"],
            "filename": doc["filename"],
            "tags": doc["tags"],
            "mtime": doc["mtime"],
            "hash": doc["hash"],
            "chunk_version": CHUNK_VERSION,
            "chunk_count": len(raw_chunks),
            "section": chunk.title,
            "chunk_index": chunk_index,
            "chunk_text": chunk.body,
            "parent_text": "\n\n".join(
                part for neighbor in raw_chunks[max(0, chunk_index - 1):chunk_index + 2]
                for part in (neighbor.prefix, neighbor.body) if part
            ),
            "point_id": point_id,
        })
    return result
