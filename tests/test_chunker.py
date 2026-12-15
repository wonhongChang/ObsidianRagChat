import re

import pytest

from embed.chunker import chunk_document, _count_tokens, _sliding_window_split


def _doc(text: str) -> dict:
    return {
        "text": text,
        "filename": "short.md",
        "path": "notes/short.md",
        "tags": ["test"],
        "mtime": 0,
        "hash": "hash",
    }


def test_short_note_still_creates_chunk():
    chunks = chunk_document(_doc("# Idea\nTiny note."))

    assert len(chunks) == 1
    assert chunks[0]["chunk_index"] == 0
    assert chunks[0]["chunk_text"] == "# Idea\nTiny note."
    assert chunks[0]["section"] == "Idea"


def test_empty_note_creates_no_chunks():
    assert chunk_document(_doc("   \n")) == []


def test_short_fact_remains_searchable_beside_a_longer_section():
    key = "## Key\nRESTORE-CHECK-17"
    detail = "## Detail\n" + " note" * 48
    assert (_count_tokens(key), _count_tokens(detail)) == (9, 51)
    chunks = chunk_document(_doc(key + "\n" + detail))
    bodies = [c["chunk_text"] for c in chunks]
    assert any(key in body for body in bodies)
    assert any(detail in body for body in bodies)


def test_many_short_sections_keep_all_facts_in_order_within_budget():
    text = "\n".join(f"## Key{i}\nRESTORE-CHECK-{i}" for i in range(100))
    assert _count_tokens(text) == 1099
    chunks = chunk_document(_doc(text))
    assert all(0 < _count_tokens(c["chunk_text"]) <= 512 for c in chunks)
    facts = [n for c in chunks for n in re.findall(
        r"^## Key(\d+)\nRESTORE-CHECK-\1$", c["chunk_text"], re.MULTILINE
    )]
    assert facts == [str(i) for i in range(100)]
    assert all(c["chunk_text"] in c["parent_text"] for c in chunks)


def test_heading_only_parent_keeps_the_section_label_across_windows():
    text = "# Handbook\n\n## Recovery\n" + " note" * 750 + "\n## Contacts\nCall the desk."
    first, second, last = chunk_document(_doc(text))
    assert first["chunk_text"].startswith("## Recovery\n")
    assert "# Handbook" in first["parent_text"]
    assert [c["section"] for c in (first, second, last)] == ["Recovery", "Recovery", "Contacts"]
    assert all(c["chunk_count"] == 3 for c in (first, second, last))


def test_short_sections_do_not_cross_a_new_parent_heading():
    text = "## Old\nLimit: 10\n# New policy\n## Current\nLimit: 100 days"
    first, second = chunk_document(_doc(text))
    assert first["chunk_text"] == "## Old\nLimit: 10"
    assert second["chunk_text"] == "## Current\nLimit: 100 days"
    assert "# New policy" in second["parent_text"]
    assert second["section"] == "Current"


def test_window_start_inside_a_line_cannot_become_a_heading():
    text = "## Recovery\n" + " note" * 459 + "# Not a heading" + " more" * 800
    chunks = chunk_document(_doc(text))
    assert chunks[1]["chunk_text"].startswith("# Not a heading")
    assert {c["section"] for c in chunks} == {"Recovery"}


def test_merged_siblings_identify_both_sections():
    chunk, = chunk_document(_doc("## Recovery\nLimit 10\n## Cancellation\nLimit 100"))
    assert chunk["section"] == "Recovery / Cancellation"


def test_leading_tag_block_is_not_a_separate_search_result():
    tags = "#Tag #Lang"
    body = "## Recovery\n" + " note" * 65
    text = tags + "\n\n# Main\n" + body
    chunk, = chunk_document(_doc(text))
    assert chunk["chunk_text"] == body
    assert tags in chunk["parent_text"] and "# Main" in chunk["parent_text"]
    assert chunk["section"] == "Recovery"
    assert chunk_document(_doc(tags))[0]["chunk_text"] == tags


@pytest.mark.parametrize("rule", ["---", "****", "___"])
def test_tag_preamble_with_separator_stays_in_context_not_the_ranking(rule):
    prefix = f"#Lab #Release\n\n{rule}"
    body = "## Window\nOpen at 7."
    chunk, = chunk_document(_doc(prefix + "\n" + body))
    assert chunk["chunk_text"] == body
    assert chunk["parent_text"].startswith(prefix)
    assert chunk_document(_doc(prefix))[0]["chunk_text"] == prefix


def test_preamble_with_a_real_fact_is_not_dropped():
    intro = "#Lab #Release\n\n---\nLimit: 17"
    chunks = chunk_document(_doc(intro + "\n## Window\n" + " note" * 60))
    assert intro in chunks[0]["chunk_text"]


def test_long_tag_preamble_does_not_compete_with_body_text():
    tags = " ".join(f"#Tag{i}" for i in range(40))
    chunk, = chunk_document(_doc(tags + "\n---\n## Terms\nLimit: 17"))
    assert chunk["chunk_text"] == "## Terms\nLimit: 17"
    assert tags in chunk["parent_text"]


def test_bare_title_does_not_change_existing_embedding_inputs():
    recovery = "## Recovery\n" + " note" * 750
    contacts = "## Contacts\n" + " item" * 45
    expected = _sliding_window_split(recovery, 512, 50) + [contacts]
    text = f"# Handbook\n{recovery}\n{contacts} "
    assert [c["chunk_text"] for c in chunk_document(_doc(text))] == expected


@pytest.mark.parametrize("suffix, sizes", [("", [512, 512]), (" end", [512, 512, 51])])
def test_only_skip_tail_when_it_has_no_new_tokens(suffix, sizes):
    chunks = chunk_document(_doc(" note" * 974 + suffix))
    assert [_count_tokens(c["chunk_text"]) for c in chunks] == sizes
    if suffix:
        assert chunks[-1]["chunk_text"].endswith(suffix)


@pytest.mark.parametrize("char", ["힣", "栃"])
@pytest.mark.parametrize("prefix_tokens", [461, 511])
def test_complete_characters_at_both_window_boundaries(char, prefix_tokens):
    # Put the character across the nominal second start or first end, respectively.
    text = " note" * prefix_tokens + char + " end" * 90
    first, second = _sliding_window_split(text, 512, 50)
    assert text.startswith(first) and text.endswith(second)
    assert len(first) + len(second) > len(text)
    assert max(_count_tokens(first), _count_tokens(second)) <= 512


def test_long_sections_respect_size_and_overlap():
    from embed.chunker import _encoding
    text = "Repeatable token window. " * 500
    windows = _sliding_window_split(text, 512, 50)
    tokens = _encoding.encode(text)
    assert len(windows) > 1
    for i, window in enumerate(windows):
        assert window == _encoding.decode(tokens[i * 462:i * 462 + 512])
        assert _count_tokens(window) <= 512


def test_late_evidence_and_adjacent_chunks_in_parent():
    text = "# Overview\n" + "Background information. " * 800
    text += "\n## Recovery\nThe recovery code is DELTA-42. " + "Recovery procedure. " * 50
    chunks = chunk_document(_doc(text))
    target = next(c for c in chunks if "DELTA-42" in c["chunk_text"])
    assert "DELTA-42" not in text[:4000]
    assert target["chunk_text"] in target["parent_text"]
    assert target["section"] == "Recovery"
    assert all(c["chunk_count"] == len(chunks) for c in chunks)
    assert all(_count_tokens(c["chunk_text"]) <= 512 for c in chunks)


def test_ids_are_stable_per_content_generation():
    doc = _doc("# Short\nA small note.")
    same = chunk_document(doc)[0]["point_id"]
    assert chunk_document(dict(doc))[0]["point_id"] == same
    assert chunk_document({**doc, "hash": "changed"})[0]["point_id"] != same
