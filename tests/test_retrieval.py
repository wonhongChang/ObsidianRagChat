from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from qdrant_client.models import ScoredPoint

from rag.context import MAX_NOTE_TOKENS, note_context
from rag.retrieval import filename_keywords, filename_match_score, path_match_score, fuse_document_ranks, group_evidence


def point(number, path, score, text):
    return ScoredPoint(id=number, version=1, score=score, payload={
        "path": path, "filename": path, "chunk_text": text,
        "parent_text": "Old introduction.", "tags": [],
    })


def test_secondary_evidence_survives_document_deduplication():
    chunks = [point(1, "guide.md", .8, "The exam lasts 80 minutes."),
              point(2, "guide.md", .79, "Renewal requires an online assessment.")]
    result = group_evidence(chunks, 1)
    assert len(result) == 1
    assert result[0].score == .8
    assert "Renewal requires" in note_context(result[0].payload)
    assert "retrieved_chunks" not in chunks[0].payload


@pytest.mark.parametrize("best_hash,other_hash", [
    ("v1", "v2"), ("v1", None), (None, "v2"), (None, None),
])
def test_same_path_keeps_only_evidence_from_the_top_hit_version(best_hash, other_hash):
    other = point(1, "limits.md", .8, "Limit 20")
    best = point(2, "limits.md", .9, "Limit 10")
    detail = point(3, "limits.md", .7, "Applies to archived items.")
    if best_hash:
        best.payload["hash"] = detail.payload["hash"] = best_hash
    if other_hash:
        other.payload["hash"] = other_hash

    result, = group_evidence([other, best, detail], limit=3)
    assert result.id == best.id
    expected = ["Limit 10", "Limit 20"] if best_hash == other_hash else ["Limit 10"]
    assert [e["text"] for e in result.payload["retrieved_chunks"]] == expected + ["Applies to archived items."]


@pytest.mark.parametrize("best_version,other_version", [
    ("newer", "older"), ("newer", None), (None, "newer"),
])
def test_same_hash_does_not_mix_different_chunk_policies(best_version, other_version):
    best = point(1, "guide.md", .9, "First fact.")
    other = point(2, "guide.md", .8, "First fact. Second fact.")
    detail = point(3, "guide.md", .7, "Second fact.")
    for hit, version in [(best, best_version), (other, other_version), (detail, best_version)]:
        hit.payload["hash"] = "same-content"
        if version is not None:
            hit.payload["chunk_version"] = version

    result, = group_evidence([other, best, detail], limit=3)
    assert [e["text"] for e in result.payload["retrieved_chunks"]] == ["First fact.", "Second fact."]


def test_duplicate_chunks_and_document_limit():
    chunks = [point(i, "same.md", 1 - i * .01, f"fact {i}") for i in range(1, 8)]
    chunks.insert(1, point(50, "same.md", .98, "fact 1"))
    chunks.append(point(60, "other.md", .9, "Other fact"))
    result = group_evidence(chunks, 2)
    assert len(result) == 2
    assert [e["text"] for e in result[0].payload["retrieved_chunks"]] == [f"fact {i}" for i in range(1, 6)]


def test_code_indentation_is_not_treated_as_duplicate_evidence():
    first = "if ready:\n    send()\nclose()"
    second = "if ready:\n    send()\n    close()"
    result = group_evidence([point(1, "guide.md", .8, first), point(2, "guide.md", .7, second)], 1)
    assert len(result[0].payload["retrieved_chunks"]) == 2
    context = note_context(result[0].payload)
    assert first in context and second in context


def test_filename_keywords_do_not_split_latin_words():
    keywords = filename_keywords("ExampleService AI-204 도서추천 図書館")
    assert "exampleservice" in keywords and "ai-204" in keywords
    assert "am" not in keywords and "ice" not in keywords
    assert "도서" in keywords and "図書館" in keywords


def test_title_matches_whole_latin_terms_and_cjk_substrings():
    assert filename_match_score("ram setup", "program.md") == 0
    assert filename_match_score("Kafka 설정", "JG_Configure_Kafka.md") == 5
    assert filename_match_score("도서 추천", "도서추천.md") == 4
    assert filename_match_score("AI-204 준비", "Azure AI-204.md") == 6


def test_generic_question_words_are_not_title_signals():
    query = "어떤 방식으로 사용자 정보를 알려줘"
    assert filename_match_score(query, "어떤 업무와 사용자 정보.md") == 0
    assert filename_match_score(query, "사용법.md") == 0


def test_explicit_folder_name_scopes_project_without_substring_matching():
    assert path_match_score("AtlasBoard cache policy", "Projects/AtlasBoard/cache.md") == 10
    assert path_match_score("AtlasBoard cache policy", "Resources/Interview/atlas.md") == 0
    assert path_match_score("board settings", "Projects/AtlasBoard/cache.md") == 0
    assert path_match_score("AtlasBoard cache policy", "Projects\\AtlasBoard\\cache.md") == 10


@pytest.mark.parametrize("second", ["distinct", "repeat", "obsolete", "different_policy"])
def test_title_tie_uses_two_distinct_body_hits_from_the_same_revision(second):
    from rag.retrieval import rank_title_paths

    a, b = "AtlasBoard/A.md", "AtlasBoard/B.md"
    paths = [a, b, "background.md"]
    candidates = [{"path": p, "filename": p.split("/")[-1]} for p in paths]
    hits = [point(1, a, .91, "One high match"), point(2, b, .90, "Start"),
            point(3, b, .89, "Start" if second == "repeat" else "End"),
            point(4, paths[-1], .45, "Background")]
    if second == "obsolete":
        hits[2].payload["hash"] = "old"
    if second == "different_policy":
        hits[2].payload["chunk_version"] = 1
    ranked = rank_title_paths({"atlasboard"}, candidates, paths, hits)
    assert ranked == ([b, a] if second == "distinct" else [a, b])
    assert hits[0].score == .91


def test_tag_only_notes_and_body_text_are_not_hidden():
    from rag.retrieval import is_preamble_hit

    hit = point(1, "topic.md", .9, "#Lab #Release\n\n---")
    hit.payload.update(chunk_index=0, chunk_count=2)
    assert is_preamble_hit(hit)
    hit.payload["chunk_count"] = 1
    assert not is_preamble_hit(hit)
    hit.payload.update(chunk_count=2, chunk_text="#Lab #Release\n\n---\nLimit: 20")
    assert not is_preamble_hit(hit)


def test_rank_fusion_restores_title_signal_without_changing_vector_scores():
    chunks = [point(1, "a.md", .8, "a"), point(2, "b.md", .7, "b"), point(3, "title.md", .3, "c")]
    result = fuse_document_ranks(chunks, ["a.md", "b.md"], ["title.md"], 2)
    assert [r.payload["path"] for r in result] == ["a.md", "title.md"]
    assert [r.score for r in result] == [.8, .3]
    assert all("retrieval_score" in r.payload for r in result)


def test_exact_document_copies_do_not_get_extra_votes_or_slots():
    first, copy, other = point(1, "a.md", .8, "same"), point(2, "copy.md", .79, "same"), point(3, "b.md", .7, "different")
    first.payload["hash"] = copy.payload["hash"] = "same-full-document-hash"
    result = fuse_document_ranks([first, copy, other], ["a.md", "copy.md", "b.md"], [], 2)
    assert [r.payload["path"] for r in result] == ["a.md", "b.md"]
    assert result[0].payload["equivalent_paths"] == ["copy.md"]
    assert result[0].payload["retrieval_score"] == 1 / 61


def test_similar_versions_with_different_hashes_are_not_merged():
    old, new = point(1, "old.md", .8, "Limit 10"), point(2, "new.md", .79, "Limit 20")
    old.payload["hash"], new.payload["hash"] = "old", "new"
    assert len(fuse_document_ranks([old, new], ["old.md", "new.md"], [], 2)) == 2


def test_context_preserves_evidence_before_bounded_parent():
    import tiktoken
    payload = {"retrieved_chunks": [{"text": "First fact."}, {"text": "Second fact."}],
               "parent_text": "First fact. " + "background " * 10000}
    context = note_context(payload)
    assert context.startswith("First fact.\n\nSecond fact.")
    assert context.count("First fact.") == 1
    assert len(tiktoken.encoding_for_model("gpt-4o-mini").encode(context)) <= MAX_NOTE_TOKENS


def test_filename_candidate_cannot_displace_more_relevant_document(services, monkeypatch):
    from search import notes as note_search
    from search import document_index
    relevant = point(1, "auth.md", .8, "Passwords use a one-way hash.")
    unrelated = point(2, "ExampleService_plan.md", .2, "A future plan.")
    search = Mock(side_effect=[SimpleNamespace(points=[relevant]), SimpleNamespace(points=[unrelated])])
    monkeypatch.setattr(services.store, "client", SimpleNamespace(query_points=search))
    monkeypatch.setattr(note_search, "embed_texts", lambda texts: [[1, 0, 0]])
    monkeypatch.setattr(document_index, "es", SimpleNamespace(search=Mock(return_value={
        "hits": {"hits": [{"_source": {"path": "ExampleService_plan.md", "filename": "ExampleService_plan.md"}}]}
    })))
    results = note_search.search_relevant_notes("ExampleService password storage", limit=1)
    assert results[0].payload["path"] == "auth.md"
    assert results[0].score == .8
    assert unrelated.score == .2


@pytest.mark.parametrize("late_page_error", [False, True])
def test_late_filename_candidate_or_dense_only_on_incomplete_scan(services, monkeypatch, late_page_error):
    from search import notes as note_search
    from search import document_index

    dense = point(1, "a.md", .9, "first")
    target = point(2, "zzz/Beacon.md", .7, "second")
    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    monkeypatch.setattr(services.qdrant, "query_points", Mock(return_value=SimpleNamespace(points=[dense, target])))

    def hit(path):
        return {"_source": {"path": path, "filename": path.split("/")[-1]}, "sort": [path]}

    # The first page contains substrings, not whole Latin keywords.
    page = [hit(f"BeaconX{i:04}.md") for i in range(1000)]
    if late_page_error:
        page[0] = hit("000/Beacon.md")
    search = Mock(side_effect=[
        {"hits": {"hits": page, "total": {"value": 1001, "relation": "eq"}}},
        RuntimeError("interrupted") if late_page_error else {"hits": {"hits": [hit(target.payload["path"])]}},
    ])
    monkeypatch.setattr(document_index.es, "search", search)
    hits = note_search.search_relevant_notes("Beacon", limit=2)
    assert search.call_count == 2
    assert search.call_args.kwargs["search_after"] == page[-1]["sort"]
    assert [p.id for p in hits] == ([1, 2] if late_page_error else [2, 1])
    assert services.qdrant.query_points.call_count == 1


def test_one_long_title_match_cannot_consume_all_extra_slots(services, monkeypatch):
    from qdrant_client.models import PointStruct
    from search import notes as note_search
    from search import document_index

    services.store.ensure_collection_exists(3)
    paths = ["dense.md"] * 50 + ["Beacon-plan.md"] * 12 + ["Beacon-policy.md"]
    services.qdrant.upsert(collection_name=services.store.COLLECTION_NAME, points=[
        PointStruct(id=i, vector=[float(100 - i), 50., 0.], payload={
            "path": path, "filename": path, "chunk_text": f"fact {i}",
        }) for i, path in enumerate(paths)
    ])
    monkeypatch.setattr(note_search, "embed_texts", services.embed)
    monkeypatch.setattr(document_index.es, "search", Mock(return_value={"hits": {"hits": [
        {"_source": {"path": p, "filename": p}} for p in ("Beacon-plan.md", "Beacon-policy.md")
    ]}}))
    hits = note_search.search_relevant_notes("Beacon", limit=3)
    assert {p.payload["path"] for p in hits} == set(paths)
    assert all(len(p.payload["retrieved_chunks"]) <= 5 for p in hits)


def test_path_prefilter_preserves_title_substrings_and_folder_matches(services, monkeypatch):
    from rag.retrieval import rank_title_paths
    from search import document_index

    docs = [
        {"path": "AtlasBoard/notes.md", "filename": "notes.md"},
        {"path": "notes/공유_도서.md", "filename": "공유_도서.md"},
        {"path": "notes/図書館.md", "filename": "図書館.md"},
        {"path": "program.md", "filename": "program.md"},
    ]

    def search(*, query, **kwargs):
        clauses = query["bool"]["should"]
        globs = [clause["wildcard"]["path"] for clause in clauses]
        assert all(g["case_insensitive"] for g in globs)
        return {"hits": {"hits": [
            {"_source": doc} for doc in docs
            if any(g["value"].strip("*") in doc["path"].casefold() for g in globs)
        ]}}

    monkeypatch.setattr(document_index.es, "search", search)
    terms = filename_keywords("AtlasBoard 도서추천 図書館から ram")
    paths = rank_title_paths(terms, document_index.filename_candidates(terms), [])
    assert paths == ["AtlasBoard/notes.md", "notes/図書館.md", "notes/공유_도서.md"]


def test_title_signal_is_optional_for_empty_and_very_long_queries(services, monkeypatch):
    from search import document_index

    search = Mock(return_value={"hits": {"hits": []}})
    monkeypatch.setattr(document_index.es, "search", search)
    assert list(document_index.filename_candidates(set())) == []
    search.assert_not_called()
    terms = {f"topic{i:03}" for i in range(100)}
    assert list(document_index.filename_candidates(terms)) == []
    assert search.call_args.kwargs["query"] == {"match_all": {}}
