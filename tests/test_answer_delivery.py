"""Real endpoints and generator with synthetic hits, model events and cache."""
import asyncio
import json
from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient


QUESTION = "How long does it take?"
REWRITTEN = "How long does the import process take?"


@pytest.fixture
def delivery(services, monkeypatch):
    import app
    from rag import generator as g

    cache = {}
    epoch = Mock(return_value="A")
    monkeypatch.setattr(app, "cache_generation", epoch)
    monkeypatch.setattr(app, "get_cached_rag", cache.get)
    monkeypatch.setattr(app, "set_cached_rag", cache.__setitem__)
    hit = Obj(id=1, score=.8, payload={
        "filename": "Demo", "path": "do-not-expose", "chunk_text": "x" * 510 + " 12 minutes",
    })
    monkeypatch.setattr(g, "search_relevant_notes", Mock(return_value=[hit]))
    monkeypatch.setattr(g, "_rewrite_query_standalone", lambda *_: REWRITTEN)
    state = Obj(draft="12 minutes. [Note 1]", stopped=False, failure=None)

    def model(messages, cap, *, stream=False):
        assert "12 minutes" in messages[-1]["content"]
        r = Obj(status="completed", output_text=state.draft)
        if not stream:
            return r

        def events():
            try:
                for delta in [state.draft[:4], state.draft[4:]]:
                    yield Obj(type="response.output_text.delta", delta=delta)
                if state.failure == "mismatch":
                    r.output_text = "different"
                yield Obj(type="response.incomplete" if state.failure == "incomplete" else "response.completed", response=r)
            finally:
                state.stopped = True

        return events()

    request = Mock(side_effect=model)
    monkeypatch.setattr(g, "_request", request)
    with TestClient(app.app) as client:
        yield Obj(app=app, g=g, cache=cache, epoch=epoch, client=client, request=request, state=state)


def fetch(x, stream, **options):
    payload = {"query": QUESTION, "response_language": "en", **options}
    url = "/api/search" + ("/stream" if stream else "")
    response = x.client.post(url, json=payload)
    response.raise_for_status()
    assert "do-not-expose" not in response.text
    if not stream:
        result = response.json()
        return result["data"]["answer"], result["data"]["sources"], result["cached"]
    frames = [json.loads(line[6:]) for line in response.text.splitlines() if line]
    sources, done = frames[-2:]
    assert sources["type"] == "sources" and done["type"] == "done"
    assert all(f["type"] == "token" for f in frames[:-2])
    answer = "".join(f["content"] for f in frames[:-2])
    assert done.get("answer", answer) == answer
    return answer, sources["sources"], done.get("cached", False)


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("followup", [True, False])
def test_one_final_answer_across_transports(delivery, stream, followup):
    x = delivery
    history = [{"role": "user", "content": "Explain the import process."}] if followup else []
    answer, sources, hit = fetch(x, stream, history=history)
    assert answer == "12 minutes. [Note 1]" and not hit
    assert len(sources[0]["text"]) == 500
    assert (answer, sources, True) == fetch(x, not stream, history=history)
    assert x.request.call_count == 1
    assert x.g.search_relevant_notes.call_args.args[0] == (REWRITTEN if followup else QUESTION)
    assert len(x.cache) == 1
    assert next(iter(x.cache.values()))["answer"] == answer
    assert "do-not-expose" not in str(x.cache)


@pytest.mark.parametrize("epochs", [[None], ["old", "new"], ["old", None]])
@pytest.mark.parametrize("stream", [True, False])
def test_invalidation_or_redis_failure_skips_write(delivery, epochs, stream):
    delivery.epoch.side_effect = epochs
    assert fetch(delivery, stream)[0] == delivery.state.draft
    assert not delivery.cache


def test_generation_changes_between_validation_and_write(delivery, monkeypatch):
    # A new reader must miss even if an old writer passed its last check.
    def late_write(key, data):
        delivery.epoch.return_value = "B"
        delivery.cache[key] = data

    monkeypatch.setattr(delivery.app, "set_cached_rag", late_write)
    assert not fetch(delivery, False)[-1]
    delivery.state.draft = "New answer"
    assert fetch(delivery, True)[0] == "New answer"
    assert delivery.request.call_count == 2


def test_followup_cache_is_scoped_to_the_conversation(delivery):
    query = "그 설정값은?"
    assert not fetch(delivery, False, query=query)[-1]
    for topic in ["Redis", "Qdrant"]:
        history = [{"role": "user", "content": topic + " 설정 알려줘"}]
        delivery.state.draft = topic
        assert not fetch(delivery, False, query=query, history=history)[-1]
        answer, _, hit = fetch(delivery, True, query=query, history=history)
        assert hit and answer == topic
    assert delivery.request.call_count == 3


@pytest.mark.parametrize("stream", [True, False])
def test_price_comparison_only_delivers_and_caches_the_calculated_answer(delivery, stream, monkeypatch):
    x = delivery
    query = "Which is cheaper for two nights?"
    x.g.search_relevant_notes.return_value = [
        Obj(id=i, score=.9, payload={"filename": f"{name}.md", "chunk_text": body})
        for i, name, body in ((1, "Elm", "Elm $7 per night plus $3 once."),
                              (2, "Ash", "Ash $9 per night."))
    ]
    extraction = {"status": "comparable", "quantity": 2, "offers": [
        {"name": "Elm", "source": 1, "rate": "$7", "once": "$3"},
        {"name": "Ash", "source": 2, "rate": "$9", "once": None},
    ]}
    create = Mock(return_value=Obj(status="completed", output_text=json.dumps(extraction)))
    monkeypatch.setattr(x.g.openai_client.responses, "create", create)
    answer, sources, cached = fetch(x, stream, query=query)
    assert not cached and "offers" not in answer and answer.endswith("Elm is cheaper by $1.")
    assert (answer, sources, True) == fetch(x, not stream, query=query)
    create.assert_called_once()
    assert create.call_args.kwargs["store"] is False
    x.request.assert_not_called()


@pytest.mark.parametrize("stream", [True, False])
def test_price_selection_preserves_original_ids_and_context(delivery, stream, monkeypatch):
    x = delivery
    x.g.search_relevant_notes.return_value = [
        Obj(id=i, score=.9, payload={"filename": f"{name}.md", "chunk_text": text})
        for i, (name, text) in enumerate([
            ("Bus", "Fare $2"), ("Elm", "$7 per night plus $3 once."),
            ("Snack", "Snack $4"), ("Trip", "Walk 12 minutes"), ("Ash", "$9 per night.")], 1)
    ]
    data = {"status": "comparable", "quantity": 2, "offers": [
        {"name": "Elm", "source": 2, "rate": "$7", "once": "$3"},
        {"name": "Ash", "source": 5, "rate": "$9", "once": None},
    ]}
    create = Mock(return_value=Obj(status="completed", output_text=json.dumps(data)))
    monkeypatch.setattr(x.g.openai_client.responses, "create", create)
    query = "Which is cheaper for two nights, Elm or Ash?"
    answer, sources, _ = fetch(x, stream, query=query)
    assert len(sources) == 5 and "[노트 2]" in answer and "[노트 5]" in answer
    assert answer.endswith("Elm is cheaper by $1.")
    assert "Fare $2" in create.call_args.kwargs["input"][-1]["content"]
    x.request.assert_not_called()
    data["offers"][1].update(name="Bus", source=1, rate="$2")
    create.return_value.output_text = json.dumps(data)
    x.cache.clear()
    assert fetch(x, stream, query=query)[0] == x.state.draft
    assert "Fare $2" in x.request.call_args.args[0][-1]["content"]
    # Matching IDs alone are insufficient. Never expose a calculated winner
    # or a claim of missing evidence just because the extracted amount is bad.
    data["offers"][1].update(name="Ash", source=5, rate="$8")
    create.return_value.output_text = json.dumps(data)
    x.cache.clear()
    assert fetch(x, stream, query=query)[0] == x.state.draft
    assert x.request.call_count == 2


def test_inconclusive_price_extraction_counts_both_requests(delivery):
    response = Obj(usage=Obj(input_tokens=20, output_tokens=5, total_tokens=25))
    first = {"prompt_tokens": 13, "completion_tokens": 2, "total_tokens": 15}
    assert delivery.g._answer_usage(first, response) == {
        "prompt_tokens": 33, "completion_tokens": 7, "total_tokens": 40}


def test_cache_distinguishes_identifier_case_and_response_language(delivery):
    for query, language in [("ModeX", "ko"), ("Modex", "ko"), ("ModeX", "ja")]:
        delivery.state.draft = f"{query} ({language})"
        assert not fetch(delivery, False, query=query, response_language=language)[-1]
    answer, _, hit = fetch(delivery, True, query="ModeX", response_language="ko")
    assert hit and answer == "ModeX (ko)"
    assert delivery.request.call_count == 3


@pytest.mark.parametrize("failure", ["incomplete", "mismatch"])
def test_provider_failure_never_commits(delivery, failure):
    delivery.state.failure = failure
    response = delivery.client.post("/api/search/stream", json={"query": "Compare"})
    kinds = [json.loads(line[6:])["type"] for line in response.text.splitlines() if line]
    assert kinds[-1] == "error" and "done" not in kinds
    assert delivery.state.stopped and not delivery.cache


def test_stream_close_releases_provider_and_skips_cache(delivery):
    request = delivery.app._Search(delivery.app.QueryRequest(query="Compare"))
    gen = delivery.app._stream_and_cache(request, delivery.g.generate_answer_stream(**request.args))
    assert json.loads(next(gen)[6:])["type"] == "token"
    gen.close()
    assert delivery.state.stopped and not delivery.cache


def test_disconnect_after_rewrite_prevents_retrieval(delivery, monkeypatch):
    x = delivery
    monkeypatch.setattr(x.g, "check_cancelled", Mock(side_effect=[None, asyncio.CancelledError()]))
    with pytest.raises(asyncio.CancelledError):
        next(x.g.generate_answer_stream("And that?", history=[{"role": "user", "content": "Earlier"}]))
    x.g.search_relevant_notes.assert_not_called()
    x.request.assert_not_called()


@pytest.mark.parametrize("end", ["missing_answer", "duplicate", "after_done", "no_sources"])
def test_bad_stream_never_reaches_done_or_cache(delivery, monkeypatch, end):
    x = delivery
    frames = [{"type": "token", "content": "A"}]
    if end != "no_sources":
        frames.append({"type": "sources", "sources": []})
    done = {"type": "done", "answer": "A"}
    frames.append({"type": "done"} if end == "missing_answer" else done)
    if end in {"duplicate", "after_done"}:
        frames.append(done if end == "duplicate" else {"type": "token", "content": "B"})
    monkeypatch.setattr(x.app, "generate_answer_stream", lambda **kw: iter(frames))
    response = x.client.post("/api/search/stream", json={"query": "Plain question"})
    kinds = [json.loads(line[6:])["type"] for line in response.text.splitlines() if line]
    assert kinds[-1] == "error" and "done" not in kinds and not x.cache
