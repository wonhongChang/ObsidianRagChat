from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Literal
from rag.generator import generate_answer_with_rag, generate_answer_stream
from rag.model_config import CHAT_MODEL, ChatModel, retrieval_mode
from search.cache import cache_generation, get_cached_rag, set_cached_rag, clear_all_cache, get_cache_stats, normalize_query
from search.question_detector import is_independent_question
import uvicorn
from time import perf_counter
import json
import logging

logger = logging.getLogger(__name__)

app = FastAPI(title="Obsidian RAG Search")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Vite dev server
    allow_methods=["*"],
    allow_headers=["*"],
)

class Message(BaseModel):
    role: str  # 'user' or 'assistant'
    content: str

ResponseLanguage = Literal["auto", "ko", "en", "ja"]

class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=50)  # 기본값 5개 (성능 최적화)
    ignore_token_limit: bool = False  # 토큰 제한 무시 옵션
    model: ChatModel = CHAT_MODEL
    response_language: ResponseLanguage = "auto"  # auto=질문 언어, ko/en/ja=고정 응답 언어
    history: List[Message] = Field(default_factory=list)


_ZERO_USAGE = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


class _Search:
    """JSON and SSE use the same conversation window and index generation."""

    def __init__(self, request: QueryRequest):
        self.start = perf_counter()
        history = request.history[-15:]
        self.independent = bool(history and is_independent_question(request.query, history))
        if self.independent:
            history = []
        self.args = dict(query=request.query, top_k=request.top_k, model=request.model,
                         ignore_token_limit=request.ignore_token_limit, response_language=request.response_language,
                         history=[msg.model_dump() for msg in history])
        self.generation = cache_generation()
        self.key = json.dumps({
            **self.args, "query": normalize_query(request.query),
            "mode": retrieval_mode(), "generation": self.generation,
        }, ensure_ascii=False, sort_keys=True)

    def cached(self):
        if not self.generation:
            return None
        result = get_cached_rag(self.key)
        if not result or not isinstance(result.get("answer"), str) or not result["answer"].strip():
            return None
        if not isinstance(result.get("sources"), list):
            return None
        return dict(result, elapsed_time=perf_counter() - self.start, usage=_ZERO_USAGE)

    def save(self, result):
        # A late write after this check is still unreachable under the next generation.
        if self.generation and cache_generation() == self.generation:
            set_cached_rag(self.key, result)


@app.post("/api/search")
def search(query_request: QueryRequest):
    try:
        request = _Search(query_request)
        result = request.cached()
        cached = result is not None
        if not cached:
            result = generate_answer_with_rag(**request.args)
            request.save(result)
        return {"success": True, "data": result, "cached": cached, "independent_question": request.independent}
    except Exception as e:
        logger.error("RAG search failed (%s)", type(e).__name__)
        raise HTTPException(status_code=500, detail="RAG search failed") from e


def _sse(event):
    return f"data: {json.dumps(event)}\n\n"


def _stream_and_cache(request, gen):
    parts = []
    sources = done = None
    try:
        for data in gen:
            if done is not None:
                raise RuntimeError("Unexpected stream event")
            if data["type"] == "token" and sources is None and isinstance(data["content"], str):
                parts.append(data["content"])
            elif data["type"] == "sources" and sources is None and isinstance(data["sources"], list):
                sources = data["sources"]
            elif data["type"] == "done":
                # Hold success until the producer has really finished.
                done = data
                continue
            else:
                raise RuntimeError("Invalid answer stream")
            yield _sse(data)
        answer = "".join(parts)
        if not done or sources is None or not answer.strip() or done.get("answer") != answer:
            raise RuntimeError("Incomplete or inconsistent answer stream")
    except Exception as e:
        logger.error("Answer stream did not finish (%s)", type(e).__name__)
        yield _sse({"type": "error", "message": "Answer generation did not finish."})
        return
    finally:
        close = getattr(gen, "close", None)
        if close:
            close()
    yield _sse(done)
    request.save({
        "answer": answer, "sources": sources, "query": request.args["query"],
        "usage": done.get("usage"), "elapsed_time": done.get("elapsed_time"),
        "response_language": request.args["response_language"],
    })


@app.post("/api/search/stream")
def search_stream(query_request: QueryRequest):
    request = _Search(query_request)
    cached = request.cached()
    if cached is not None:
        def cache_gen():
            yield _sse({"type": "token", "content": cached["answer"]})
            yield _sse({"type": "sources", "sources": cached["sources"]})
            yield _sse({"type": "done", "usage": _ZERO_USAGE, "elapsed_time": cached["elapsed_time"],
                        "cached": True, "response_language": query_request.response_language})
        return StreamingResponse(cache_gen(), media_type="text/event-stream")

    events = generate_answer_stream(**request.args)
    return StreamingResponse(_stream_and_cache(request, events), media_type="text/event-stream")


@app.get("/health")
async def health():
    """헬스 체크"""
    return {"status": "healthy", "model": CHAT_MODEL, "retrieval_mode": retrieval_mode()}

@app.delete("/api/cache")
def clear_cache():
    """모든 캐시 삭제"""
    try:
        clear_all_cache()
        return {
            "success": True,
            "message": "모든 캐시가 삭제되었습니다."
        }
    except Exception as e:
        logger.warning("Cache clear unavailable (%s)", type(e).__name__)
        raise HTTPException(503, "Cache unavailable") from e

@app.get("/api/cache/stats")
def cache_stats():
    """캐시 통계 조회"""
    try:
        stats = get_cache_stats()

        # 캐시 히트율 계산
        total_requests = stats.get("hits", 0) + stats.get("misses", 0)
        hit_rate = (stats.get("hits", 0) / total_requests * 100) if total_requests > 0 else 0

        return {
            "success": True,
            "stats": {
                "total_keys": stats.get("total_keys", 0),
                "hits": stats.get("hits", 0),
                "misses": stats.get("misses", 0),
                "hit_rate": f"{hit_rate:.1f}%",
                "memory_used": stats.get("memory_used", "0")
            }
        }
    except Exception as e:
        logger.warning("Cache statistics unavailable (%s)", type(e).__name__)
        raise HTTPException(503, "Cache unavailable") from e

@app.get("/api/notes/count")
def get_notes_count():
    """전체 노트 개수 조회"""
    try:
        from search.document_index import es, INDEX_NAME

        # Elasticsearch에서 전체 문서 개수 조회
        count_result = es.count(index=INDEX_NAME)
        total_count = count_result["count"]

        return {
            "success": True,
            "count": total_count
        }
    except Exception as e:
        logger.warning("Note count unavailable (%s)", type(e).__name__)
        raise HTTPException(503, "Note index unavailable") from e

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
