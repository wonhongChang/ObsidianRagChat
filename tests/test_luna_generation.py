from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest


def completed(text="One two."):
    return Obj(status="completed", output_text=text,
               usage=Obj(input_tokens=11, output_tokens=4, total_tokens=15))


@pytest.fixture
def rag(services, monkeypatch):
    from rag import generator
    hit = Obj(id=7, score=0.9, payload={"filename": "Research", "chunk_text": "Reference material.",
                                        "tags": ["study"], "section": "Notes"})
    lookup = Mock(return_value=[hit, hit])
    monkeypatch.setattr(generator, "search_relevant_notes", lookup)
    # Never send a request if an unexpected branch is taken.
    monkeypatch.setattr(generator.openai_client.chat.completions, "create", Mock(side_effect=AssertionError))
    return generator, lookup


@pytest.mark.parametrize("query,cause,visual", [
    ("그때 작동을 멈춘 이유가 뭐야?", True, False),
    ("WHY was the rollout paused?", True, False),
    ("どんな条件で切り替わりますか？", True, False),
    ("포장의 무늬를 설명해 줘.", False, True),
    ("What does the indicator look like?", False, True),
    ("案内板の目印は？", False, True),
    ("Why did the layout change?", True, True),
    ("#why #무늬 #理由 What time does the room open?", False, False),
    ("How much was the showcase?", False, False),
])
def test_detail_instructions_follow_question_not_tags_or_history(rag, monkeypatch, query, cause, visual):
    g, lookup = rag
    history = [{"role": "user", "content": "Why did the pattern change?"}]
    monkeypatch.setattr(g, "_rewrite_query_standalone", lambda *_: "reason and shape")
    messages, sources = g._answer_input(query, history, 3, False, "ja", g.CHAT_MODEL)

    prompt = messages[0]["content"]
    assert ("circumstances first" in prompt) == cause
    assert ("geometry" in prompt) == visual
    if not cause and not visual:
        assert prompt == g._answer_system_prompt("ja", "")
    assert "Answer in Japanese." in prompt
    assert lookup.call_args.args[0] == "reason and shape"
    assert messages[-1]["content"].endswith(query)
    assert sources[0]["text"] == "Reference material."


@pytest.mark.parametrize("error", [False, True], ids=["topic-omitted", "offline"])
def test_followup_keeps_user_topic_if_rewrite_omits_it(rag, monkeypatch, error):
    g, _ = rag
    query = "What was my score?"
    create = Mock(side_effect=RuntimeError("offline")) if error else Mock(return_value=completed(query))
    monkeypatch.setattr(g.openai_client.responses, "create", create)
    history = [
        {"role": "user", "content": "Tell me about Cloud Certification Z."},
        {"role": "assistant", "content": "Unverified score: 999."},
    ]
    result = g._rewrite_query_standalone(query, history)
    assert "Cloud Certification Z" in result
    assert "999" not in result
    assert query in result
    assert create.call_args.kwargs["model"] == g.CHAT_MODEL
    assert create.call_args.kwargs["store"] is False
    assert "equality versus ranges" in create.call_args.kwargs["input"][0]["content"]


def test_real_text_deltas_precede_completion_and_rewrite_is_local_to_search(rag, monkeypatch):
    g, lookup = rag
    def chunks():
        yield Obj(type="response.created")
        yield Obj(type="response.reasoning_text.delta", delta="Hidden")
        yield Obj(type="response.output_text.delta", delta="One ")
        yield Obj(type="response.output_text.delta", delta="two.")
        yield Obj(type="response.completed", response=completed())
    create = Mock(side_effect=[completed("Search this #study"), chunks()])
    monkeypatch.setattr(g.openai_client.responses, "create", create)
    stream = g.generate_answer_stream("More #study?", history=[{"role": "user", "content": "Previous #old"}])
    assert next(stream) == {"type": "token", "content": "One "}
    tail = list(stream)
    assert [part["type"] for part in tail] == ["token", "sources", "done"]
    assert tail[1]["sources"][0]["section"] == "Notes" and len(tail[1]["sources"]) == 1
    assert tail[-1]["answer"] == "One two."
    assert tail[-1]["usage"] == {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}
    assert lookup.call_count == 1 and lookup.call_args.kwargs["filter_tags"] == ["study"]
    assert "Previous #old" in lookup.call_args.args[0]
    assert [call.kwargs["stream"] for call in create.call_args_list] == [False, True]
    for call in create.call_args_list:
        assert call.kwargs["model"] == "gpt-6-luna"
        assert call.kwargs["store"] is False and call.kwargs["reasoning"] == {"effort": "none"}
        assert 0 < call.kwargs["max_output_tokens"] <= 4000
        assert "temperature" not in call.kwargs and "max_tokens" not in call.kwargs


@pytest.mark.parametrize("failure", ["response.incomplete", "response.failed", "error", "truncated", "network"])
def test_partial_stream_never_emits_success(rag, monkeypatch, failure):
    g, _ = rag
    closed = []
    def chunks():
        try:
            yield Obj(type="response.output_text.delta", delta="Partial")
            if failure == "network":
                raise ConnectionError("offline")
            if failure != "truncated":
                yield Obj(type=failure)
        finally:
            closed.append(True)
    create = Mock(return_value=chunks())
    monkeypatch.setattr(g.openai_client.responses, "create", create)
    stream = g.generate_answer_stream("Q")
    assert next(stream)["type"] == "token"
    with pytest.raises((RuntimeError, ConnectionError)):
        next(stream)
    assert closed and create.call_count == 1


@pytest.mark.parametrize("status,text", [("incomplete", "Partial"), ("failed", ""), ("completed", " ")])
def test_sync_refuses_partial_or_blank(rag, monkeypatch, status, text):
    g, _ = rag
    create = Mock(return_value=Obj(status=status, output_text=text))
    monkeypatch.setattr(g.openai_client.responses, "create", create)
    with pytest.raises(RuntimeError):
        g.generate_answer_with_rag("Q")


def test_reject_other_models_before_retrieval(rag, monkeypatch):
    g, lookup = rag
    create = Mock(side_effect=AssertionError)
    monkeypatch.setattr(g.openai_client.responses, "create", create)
    with pytest.raises(ValueError):
        g.generate_answer_with_rag("Q", model="unsupported")
    create.assert_not_called()
    lookup.assert_not_called()


def test_stream_and_normal_answers_use_the_same_scoped_evidence(rag, monkeypatch):
    g, lookup = rag
    payload = lookup.return_value[0].payload
    payload.update(
        retrieved_chunks=[{"text": "Archive settings."}],
        structured_evidence="def archive(days=7):",
    )
    create = Mock(side_effect=[
        completed(),
        [Obj(type="response.output_text.delta", delta="One two."),
         Obj(type="response.completed", response=completed())],
    ])
    monkeypatch.setattr(g.openai_client.responses, "create", create)
    question = "What is the default in Research? Is a release date specified?"
    normal = g.generate_answer_with_rag(question)
    stream = list(g.generate_answer_stream(question))
    assert stream[-1]["answer"] == normal["answer"]
    messages, streamed = [call.kwargs["input"] for call in create.call_args_list]
    assert messages == streamed
    assert "partial excerpt" in messages[0]["content"]
    assert "Do not merge settings" in messages[0]["content"]
    assert "only the note numbers that support it" in messages[0]["content"]
    assert messages[1]["content"].count("def archive(days=7):") == 1
    assert len(normal["sources"]) == 1
