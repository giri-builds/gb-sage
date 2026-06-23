from sage.agent import classifier
from sage.agent.classifier import ClassifyResult


class StubLLM:
    def __init__(self, raw: str) -> None:
        self.raw = raw
        self.last_prompt = None

    def generate(self, messages):
        self.last_prompt = messages[0]["content"]
        return self.raw


def test_parses_clean_json():
    raw = (
        '{"kb": "ai", "relevance": 0.85, "interview_value": 0.7, '
        '"signals": ["rag", "system-design"], "reason": "Discusses production RAG patterns."}'
    )
    result = classifier.classify("title", "content", llm=StubLLM(raw))
    assert result.kb == "ai"
    assert result.relevance == 0.85
    assert result.interview_value == 0.7
    assert result.signals == ["rag", "system-design"]
    assert result.accepted


def test_rejects_below_thresholds():
    raw = '{"kb": "ai", "relevance": 0.55, "interview_value": 0.6, "signals": [], "reason": "low"}'
    result = classifier.classify("t", "c", llm=StubLLM(raw))
    assert not result.accepted  # relevance < 0.6

    raw = '{"kb": "ai", "relevance": 0.7, "interview_value": 0.3, "signals": [], "reason": "low"}'
    result = classifier.classify("t", "c", llm=StubLLM(raw))
    assert not result.accepted  # interview_value < 0.4


def test_kb_none_never_accepted():
    raw = '{"kb": "none", "relevance": 0.95, "interview_value": 0.95, "signals": [], "reason": "x"}'
    result = classifier.classify("t", "c", llm=StubLLM(raw))
    assert not result.accepted
    assert result.kb == "none"


def test_clamps_out_of_range_scores():
    raw = '{"kb": "data", "relevance": 1.7, "interview_value": -0.3, "signals": [], "reason": "x"}'
    result = classifier.classify("t", "c", llm=StubLLM(raw))
    assert result.relevance == 1.0
    assert result.interview_value == 0.0


def test_garbage_response_returns_none():
    result = classifier.classify("t", "c", llm=StubLLM("Sorry I cannot answer."))
    assert result.kb == "none"
    assert result.reason == "parse-fail"
    assert not result.accepted


def test_unknown_kb_falls_back_to_none():
    raw = '{"kb": "robotics", "relevance": 0.9, "interview_value": 0.9, "signals": [], "reason": "x"}'
    result = classifier.classify("t", "c", llm=StubLLM(raw))
    assert result.kb == "none"


def test_truncates_long_content():
    long_content = "X" * 50000
    stub = StubLLM('{"kb":"ai","relevance":0.9,"interview_value":0.9,"signals":[],"reason":"x"}')
    classifier.classify("t", long_content, llm=stub)
    assert "[...truncated]" in stub.last_prompt
    assert len(stub.last_prompt) < 50000  # didn't shove all 50k chars in


def test_accepted_property_requires_real_kb():
    r = ClassifyResult(kb="ai", relevance=0.7, interview_value=0.5)
    assert r.accepted
    r = ClassifyResult(kb="none", relevance=0.9, interview_value=0.9)
    assert not r.accepted
