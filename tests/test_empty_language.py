"""Language selection must be consistent with and without retrieved notes."""
import json
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("query,setting,expected", [
    ("東京から駅まで", "auto", "ja"),
    ("인증서 정보를 알려줘", "auto", "ko"),
    ("How many retries are allowed?", "auto", "en"),
    ("정보 알려줘", "en", "en"),
    ("#Archive What is the retention period?", "auto", "en"),
    ("#補足 What’s the backup frequency?", "auto", "en"),
    ("#Archive What's the café address?", "auto", "en"),
    ("#Archive How do I get to 図書館?", "auto", "en"),
    ("#作業メモ 저장 기간을 알려줘", "auto", "ko"),
    ("#운영 保存期間は何日ですか？", "auto", "ja"),
    ("What is the limit?", "ko", "ko"),
    ("사용 기한은?", "ja", "ja"),
    ("期限はいつ？", "en", "en"),
    ("한국어と日本語", "auto", "auto"),
    ("#Archive 123", "auto", "auto"),
    ("東京駅", "auto", "auto"),
])
def test_prompt_and_empty_answer_agree(services, monkeypatch, query, setting, expected):
    from rag import generator

    monkeypatch.setattr(generator, "search_relevant_notes", Mock(return_value=[]))
    request = Mock(side_effect=AssertionError("No answer generation without sources"))
    monkeypatch.setattr(generator, "_request", request)
    prompt = generator._answer_system_prompt(setting, query)
    assert f"Language: {generator.RESPONSE_LANGUAGE_INSTRUCTIONS[expected]}" in prompt
    if expected != "auto":
        assert {"ja": "Japanese", "ko": "Korean", "en": "English"}[expected] in prompt

    result = generator.generate_answer_with_rag(query, response_language=setting)
    assert result["answer"] == generator.NO_RESULTS_MESSAGES[expected]
    assert result["response_language"] == setting
    assert result["sources"] == [] and result["usage"] is None
    request.assert_not_called()


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("followup", [False, True])
def test_empty_answer_uses_latest_question_not_rewrite(services, monkeypatch, streaming, followup):
    from rag import generator

    monkeypatch.setattr(generator, "search_relevant_notes", Mock(return_value=[]))
    monkeypatch.setattr(generator, "_rewrite_query_standalone", Mock(return_value="다시 쓴 질문"))
    request = Mock(side_effect=AssertionError("No generation"))
    monkeypatch.setattr(generator, "_request", request)
    args = {"query": "#Archive 期限はいつですか？"}
    if followup:
        args["history"] = [{"role": "user", "content": "Tell me about archiving."}]
    if streaming:
        run = generator.generate_followup_stream if followup else generator.generate_answer_stream
        events = [json.loads(event.removeprefix("data: ")) for event in run(**args)]
        assert [e["type"] for e in events] == ["token", "sources", "done"]
        result = events[-1]
        assert events[0]["content"] == result["answer"]
        assert events[1]["sources"] == []
    else:
        run = generator.generate_followup_answer if followup else generator.generate_answer_with_rag
        result = run(**args)
        assert result["sources"] == []
    assert result["answer"] == "関連するノートが見つかりませんでした。"
    assert result["response_language"] == "auto"
    assert result["usage"] is None
    request.assert_not_called()
