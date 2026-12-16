from unittest.mock import Mock, call

import pytest
import redis


@pytest.mark.parametrize("value", ["not json", "[]", "null"])
def test_invalid_cache_is_a_miss(monkeypatch, value):
    from search import cache
    monkeypatch.setattr(cache, "redis_client", Mock(get=Mock(return_value=value)))
    assert cache.get_cached_rag("query") is None


def test_cache_read_and_write_fail_open(monkeypatch):
    from search import cache
    client = Mock(
        get=Mock(side_effect=redis.ConnectionError()),
        setex=Mock(side_effect=redis.TimeoutError()),
    )
    monkeypatch.setattr(cache, "redis_client", client)
    assert cache.get_cached_rag("query") is None
    assert cache.set_cached_rag("query", {"answer": "ok"}) is False


def test_invalidation_only_deletes_rag_keys(monkeypatch):
    from search import cache
    client = Mock()
    client.scan_iter.return_value = iter(["rag:old", "rag:v2:current"])
    monkeypatch.setattr(cache, "redis_client", client)
    cache.clear_all_cache()
    client.scan_iter.assert_called_once_with(match="rag:*", count=500)
    assert client.delete.call_args_list == [call(cache.GENERATION_KEY), call("rag:old", "rag:v2:current")]
    client.flushdb.assert_not_called()


@pytest.mark.parametrize("streaming", [False, True])
def test_api_still_returns_answer_when_redis_is_down(services, monkeypatch, streaming):
    from fastapi.testclient import TestClient
    import app
    from search import cache
    monkeypatch.setattr(cache, "redis_client", Mock(
        get=Mock(side_effect=redis.ConnectionError()),
        setex=Mock(side_effect=redis.ConnectionError()),
    ))
    result = {"answer": "Known answer", "sources": [], "usage": {}, "elapsed_time": 0}
    monkeypatch.setattr(app, "generate_answer_with_rag", lambda **kwargs: result)
    events = [
        {"type": "token", "content": "Known answer"},
        {"type": "sources", "sources": []},
        {"type": "done", "answer": result["answer"], "usage": {}, "elapsed_time": 0},
    ]
    monkeypatch.setattr(app, "generate_answer_stream", lambda **kwargs: iter(events))
    with TestClient(app.app) as client:
        response = client.post("/api/search/stream" if streaming else "/api/search", json={"query": "test"})
    assert response.status_code == 200
    assert "Known answer" in response.text
    if streaming:
        assert '"type": "done"' in response.text


def test_generation_rotates_on_existing_sync_invalidation(monkeypatch):
    from search import cache
    data = {}
    client = Mock()
    client.get.side_effect = data.get
    client.set.side_effect = lambda key, value, nx: data.setdefault(key, value)
    client.scan_iter.side_effect = lambda **kw: iter(list(data))
    client.delete.side_effect = lambda *keys: [data.pop(k) for k in keys]
    monkeypatch.setattr(cache, "redis_client", client)
    before = cache.cache_generation()
    assert before and cache.cache_generation() == before
    cache.clear_all_cache()
    assert before != cache.cache_generation()
    client.get.side_effect = redis.ConnectionError()
    assert cache.cache_generation() is None
