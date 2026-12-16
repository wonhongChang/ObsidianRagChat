from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance, PayloadSchemaType
from dotenv import load_dotenv
import os

load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")

client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)

COLLECTION_NAME = "obsidian_notes"

def ensure_collection_exists(vector_size):
    """컬렉션이 없으면 생성"""
    collections = client.get_collections().collections
    collection_exists = any(c.name == COLLECTION_NAME for c in collections)
    
    if not collection_exists:
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE)
        )
        print(f"✅ '{COLLECTION_NAME}' 컬렉션 생성 완료")
        
        # 필터링에 쓰이는 필드 인덱스 생성
        for field in ("tags", "path"):
            client.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name=field,
                field_schema=PayloadSchemaType.KEYWORD
            )
        print("✅ 태그/경로 필드 인덱스 생성 완료")

def get_existing_documents():
    """Read document state; incomplete or mixed generations must be retried."""
    if not any(c.name == COLLECTION_NAME for c in client.get_collections().collections):
        return {}
    existing_docs = {}
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=COLLECTION_NAME,
            limit=1000,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for point in points:
            payload = point.payload or {}
            path = payload.get("path")
            if not path:
                continue
            state = existing_docs.setdefault(path, {
                "chunk_ids": [], "generations": set(), "counts": set(),
                "mtime": payload.get("mtime", 0),
            })
            state["chunk_ids"].append(point.id)
            state["generations"].add((payload.get("hash"), payload.get("chunk_version")))
            state["counts"].add(payload.get("chunk_count"))
        if offset is None:
            break

    for state in existing_docs.values():
        generations = state.pop("generations")
        counts = state.pop("counts")
        # A complete older generation is usable without re-embedding. A mixture
        # of policies is incomplete even if the total count happens to match.
        complete = len(generations) == 1 and (
            counts == {None} or counts == {len(state["chunk_ids"])}
        )
        state["hash"] = next(iter(generations))[0] if complete else None
    return existing_docs
