import asyncio
import json
import threading
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("method,path", [
    ("delete", "/api/cache"), ("get", "/api/cache/stats"), ("get", "/api/notes/count"),
])
def test_storage_errors_do_not_disclose_provider_details(services, monkeypatch, method, path, caplog):
    import app
    from search import document_index

    marker = "private-backend-diagnostic"
    failure = Mock(side_effect=RuntimeError(marker))
    monkeypatch.setattr(app, "clear_all_cache", failure)
    monkeypatch.setattr(app, "get_cache_stats", failure)
    monkeypatch.setattr(document_index.es, "count", failure)
    response = TestClient(app.app).request(method, path)
    assert response.status_code == 503
    assert marker not in response.text and marker not in caplog.text


@pytest.mark.parametrize("endpoint", ["/api/search", "/api/search/stream"])
@pytest.mark.parametrize("model", ["gpt-4o-mini", "gpt-5-mini", "text-embedding-3-small"])
def test_rejects_other_models_before_cache_or_provider(services, monkeypatch, endpoint, model):
    import app
    cache = Mock(side_effect=AssertionError("Invalid model reached cache"))
    monkeypatch.setattr(app, "get_cached_rag", cache)
    response = TestClient(app.app).post(endpoint, json={"query": "hello", "model": model})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "model"]
    cache.assert_not_called()


def test_cache_keys_separate_retrieval_modes_and_match_across_transports(services, monkeypatch):
    import app
    read = Mock(return_value={"answer": "cached note", "sources": []})
    monkeypatch.setattr(app, "get_cached_rag", read)
    monkeypatch.setattr(app, "cache_generation", lambda: "test")
    client = TestClient(app.app)
    keys = []
    for embedding_key, mode in [("", "lexical"), ("test-embedding-key", "hybrid")]:
        monkeypatch.setenv("OPENAI_EMBEDDING_API_KEY", embedding_key)
        assert client.get("/health").json() == {
            "status": "healthy", "model": "gpt-6-luna", "retrieval_mode": mode,
        }
        assert client.post("/api/search", json={"query": "hello"}).status_code == 200
        key = read.call_args.args[0]
        client.post("/api/search/stream", json={"query": "hello", "model": "gpt-6-luna"}).raise_for_status()
        assert key == read.call_args.args[0]
        keys.append(key)
    assert keys[0] != keys[1]


@pytest.mark.parametrize("ending", ["missing_done", "error_event", "exception"])
def test_aborted_stream_is_never_cached(services, monkeypatch, ending):
    import app

    def interrupted(**kwargs):
        yield {"type": "token", "content": "partial"}
        if ending == "exception":
            raise RuntimeError("Provider stream interrupted")
        if ending == "error_event":
            yield {"type": "error", "message": "Incomplete answer"}

    write = Mock()
    monkeypatch.setattr(app, "cache_generation", lambda: "test")
    monkeypatch.setattr(app, "get_cached_rag", lambda _: None)
    monkeypatch.setattr(app, "set_cached_rag", write)
    monkeypatch.setattr(app, "generate_answer_stream", interrupted)
    response = TestClient(app.app).post("/api/search/stream", json={"query": "hello"})
    events = [json.loads(line[6:])["type"] for line in response.text.splitlines() if line]
    assert events == ["token", "error"]
    write.assert_not_called()


@pytest.mark.parametrize("stream", [False, True])
def test_partial_lexical_results_never_generate_or_cache(services, monkeypatch, stream):
    import app
    from search import document_index
    from rag import generator

    monkeypatch.setenv("OPENAI_EMBEDDING_API_KEY", "")
    monkeypatch.setattr(app, "cache_generation", lambda: "A")
    monkeypatch.setattr(app, "get_cached_rag", lambda _: None)
    write = Mock()
    generate = Mock(side_effect=AssertionError("Unexpected model call"))
    monkeypatch.setattr(app, "set_cached_rag", write)
    monkeypatch.setattr(generator, "_request", generate)
    monkeypatch.setattr(document_index.es, "search", Mock(return_value={"timed_out": True, "hits": {"hits": []}}))
    path = "/api/search/stream" if stream else "/api/search"
    response = TestClient(app.app).post(path, json={"query": "Example"})
    if stream:
        assert json.loads(response.text.removeprefix("data: "))["type"] == "error"
    else:
        assert response.status_code == 500
    write.assert_not_called()
    generate.assert_not_called()


@pytest.mark.parametrize("stream", [False, True])
def test_health_responds_while_search_waits_on_storage(services, monkeypatch, stream):
    import app

    started = threading.Event()
    release = threading.Event()

    def delayed_cache(key):
        started.set()
        assert release.wait(timeout=3), "cache lookup blocked the event loop"
        return {"answer": "ok", "sources": []}

    monkeypatch.setattr(app, "cache_generation", lambda: "A")
    monkeypatch.setattr(app, "get_cached_rag", delayed_cache)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url="http://test") as client:
            url = "/api/search/stream" if stream else "/api/search"
            slow = asyncio.create_task(client.post(url, json={"query": "Example"}))
            try:
                assert await asyncio.to_thread(started.wait, 3)
                assert (await client.get("/health")).status_code == 200
                assert not slow.done()
            finally:
                release.set()
                response = await slow
            assert response.status_code == 200

    asyncio.run(run())
