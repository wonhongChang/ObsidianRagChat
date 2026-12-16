"""Local rules for independent questions, follow-ups and repeated queries."""

import pytest
from pydantic import BaseModel

from search.question_detector import is_independent_question


HISTORY = [{"role": "assistant", "content": "이전 답변"}]


class Message(BaseModel):
    role: str
    content: str


@pytest.mark.parametrize("previous,query,independent", [
    pytest.param("Redis 캐싱", "Redis 캐싱", True, id="exact"),
    pytest.param("Redis 캐싱 A", "Redis 캐싱 B", False, id="distinct-label"),
    pytest.param("Redis 4.20", "Redis 4.2", False, id="partial-value"),
    pytest.param("Redis 캐싱 설명해줘", "Redis 캐싱", True, id="shortened"),
    pytest.param("Redis 캐싱", "Redis 캐싱 설명해줘", True, id="expanded"),
    pytest.param("Redis 캐싱 설명해줘", "FastAPI 설명해줘", False, id="unrelated"),
    pytest.param("   Redis 캐싱", "Redis 캐싱   ", True, id="whitespace"),
    pytest.param("PYTHON 설명해줘", "python 설명해줘", True, id="case-insensitive"),
])
def test_rephrase_detection(previous, query, independent):
    history = [{"role": "user", "content": previous}, *HISTORY]
    assert is_independent_question(query, history) is independent


def test_opening_topic_is_local_to_the_current_request():
    query = "Redis 캐싱"
    related = [Message(role="user", content=query), *HISTORY]
    other = [Message(role="user", content="Qdrant"), *HISTORY]
    assert not is_independent_question(query, other)
    assert is_independent_question(query, related)
    assert not is_independent_question(query, other)


@pytest.mark.parametrize("history", [[], None])
def test_empty_history(history):
    assert is_independent_question("아무 질문", history) is True


@pytest.mark.parametrize("query", [
    "#RagChat 문서 요약해줘",
    "#RagChat タグ文書について説明してください",
    "README.md 요약해줘",
    "config.py 설명해줘",
    "package.json 내용 알려줘",
])
def test_tag_or_filename_is_independent(query):
    assert is_independent_question(query, HISTORY) is True


@pytest.mark.parametrize("query", [
    "그것에 대해서 알려줘", "그거에 관해서 설명해줘", "그 문서를 요약해줘",
    "이것을 설명해줘", "그거 다시 말해줘", "그 문서의 특징은?",
    "それについて説明してください", "これを要約して", "あれをもう一度", "それの特徴は？",
    "that document please", "this one again", "it is what", "that definition",
    "Why is that?", "how does it work", "그 config.py 파일의 특징은?",
])
def test_pronouns_take_precedence_over_topic_rules(query):
    assert is_independent_question(query, HISTORY) is False


@pytest.mark.parametrize("query", [
    "Obsidian RAG Chat에 대해서 알려줘", "FastAPI에 관해서 설명해줘",
    "Redis를 알려줘", "Python을 설명해줘", "Pagination란?", "Docker는 뭐야?",
])
def test_explicit_korean_subject_is_independent(query):
    assert is_independent_question(query, HISTORY) is True


def test_long_question_threshold():
    query = "이 프로젝트의 Redis 캐싱 전략에서 TTL 설정과 캐시 키 설계 방식을 자세히 설명해줄 수 있어"
    assert is_independent_question(query.rsplit(" ", 1)[0], HISTORY) is False
    assert is_independent_question(query, HISTORY) is True


@pytest.mark.parametrize("query", [
    "왜 Redis를 캐시로 쓰나요", "어떻게 동기화하나요", "뭐 달라진 거야",
    "what is FastAPI", "how does FastAPI work",
])
def test_interrogative_word_is_independent(query):
    assert is_independent_question(query, HISTORY) is True


@pytest.mark.parametrize("query", [
    "벡터 임베딩의 정의를 알려줘", "RAG와 파인튜닝의 차이를 설명해줘",
    "Qdrant의 특징이 뭐야", "코사인 유사도의 개념 설명",
])
def test_definition_keyword_is_independent(query):
    assert is_independent_question(query, HISTORY) is True


def test_ambiguous_defaults_to_followup():
    assert not is_independent_question("새로운 주제 질문", HISTORY)


@pytest.mark.parametrize("query", [
    "그 설정값은?", "더 자세히 설명해줘", "예시를 들어줘", "설정값은?",
    "それの設定は？", "その違いは？", "もう一度", "Why is that?", "how does it work",
])
def test_repeating_a_followup_never_discards_the_topic(query):
    history = [Message(role="user", content="Redis"), *HISTORY]
    assert not is_independent_question(query, history)
    history.extend([Message(role="user", content=query), *HISTORY])
    assert not is_independent_question(query, history)


def test_truncated_history_does_not_treat_an_assistant_as_a_topic():
    query = "Redis 캐싱"
    history = [{"role": "assistant", "content": query}, {"role": "user", "content": query}]
    assert not is_independent_question(query, history)


def test_repeated_questions_across_languages():
    korean = "문서 설명해줘"
    japanese = "タグ文書を説明して"
    assert is_independent_question(korean, [{"role": "user", "content": korean}])
    history = [{"role": "user", "content": "#RagChat " + japanese}]
    assert is_independent_question(japanese, history)
    assert not is_independent_question(korean, history)


def test_followup_then_new_topic():
    query = "#RagChat 문서 요약해줘"
    assert is_independent_question(query, []) is True
    history = [
        {"role": "user", "content": query},
        {"role": "assistant", "content": "#RagChat 문서는..."},
    ]
    assert is_independent_question("그 문서를 다시 요약해줘", history) is False
    assert is_independent_question("FastAPI에 대해서 알려줘", history) is True
