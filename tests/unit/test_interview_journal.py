import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sage.interview import journal as J


@pytest.fixture
def temp_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    yield tmp_path


def test_parse_since_formats():
    assert J.parse_since("30d") == timedelta(days=30)
    assert J.parse_since("24h") == timedelta(hours=24)
    assert J.parse_since("15m") == timedelta(minutes=15)
    assert J.parse_since("2w") == timedelta(weeks=2)


def test_parse_since_rejects_garbage():
    with pytest.raises(ValueError):
        J.parse_since("yesterday")
    with pytest.raises(ValueError):
        J.parse_since("30")
    with pytest.raises(ValueError):
        J.parse_since("d30")


def test_append_writes_jsonl(temp_home):
    e = J.JournalEntry(
        timestamp=J.now_iso(),
        mode="quiz-flash",
        kb="ai",
        topic="rag",
        question="what is MMR?",
        your_answer="reranking thing",
        kb_answer="MMR balances relevance and diversity...",
        score=0.6,
        sources=["rag/intro.md"],
    )
    J.append(e)

    raw = J.journal_path().read_text(encoding="utf-8").strip().splitlines()
    assert len(raw) == 1
    obj = json.loads(raw[0])
    assert obj["mode"] == "quiz-flash"
    assert obj["score"] == 0.6
    assert obj["sources"] == ["rag/intro.md"]


def test_load_since_filters_by_window(temp_home):
    old = J.JournalEntry(
        timestamp=(datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds"),
        mode="quiz-flash",
        kb="ai",
        topic="old",
        question="?",
        your_answer="?",
        kb_answer="?",
        score=0.1,
    )
    recent = J.JournalEntry(
        timestamp=J.now_iso(),
        mode="quiz-flash",
        kb="ai",
        topic="new",
        question="?",
        your_answer="?",
        kb_answer="?",
        score=0.9,
    )
    J.append(old)
    J.append(recent)

    entries = J.load_since("30d")
    topics = [e.topic for e in entries]
    assert "old" not in topics
    assert "new" in topics


def test_review_writes_report(temp_home, monkeypatch, tmp_path):
    from sage.config import settings

    monkeypatch.setattr(settings, "pending_dir", tmp_path / "pending")

    for score in (0.2, 0.3, 0.4):  # "weak" topic
        J.append(J.JournalEntry(J.now_iso(), "quiz-flash", "ai", "rag", "?", "?", "?", score))
    for score in (0.9, 0.85):       # "strong" topic
        J.append(J.JournalEntry(J.now_iso(), "quiz-flash", "platform", "k8s", "?", "?", "?", score))

    out = J.review("30d")
    text = out.read_text(encoding="utf-8")
    assert "ai | rag" in text
    assert "platform | k8s" in text
    assert "Suggested study focus" in text
    assert "ai / rag" in text  # weakest


def test_review_handles_empty_journal(temp_home, monkeypatch, tmp_path):
    from sage.config import settings

    monkeypatch.setattr(settings, "pending_dir", tmp_path / "pending")
    out = J.review("30d")
    text = out.read_text(encoding="utf-8")
    assert "No entries in the last 30d" in text


def test_quiz_grade_parses_clean_json():
    from sage.interview.quiz import _parse_grade

    raw = '{"score": 0.75, "feedback": "good", "model_answer": "A strong answer."}'
    g = _parse_grade(raw)
    assert g.score == 0.75
    assert g.feedback == "good"
    assert "strong answer" in g.model_answer


def test_quiz_grade_clamps_score():
    from sage.interview.quiz import _parse_grade

    g = _parse_grade('{"score": 1.5, "feedback": "x", "model_answer": "x"}')
    assert g.score == 1.0
    g = _parse_grade('{"score": -0.2, "feedback": "x", "model_answer": "x"}')
    assert g.score == 0.0


def test_quiz_grade_falls_back_to_regex():
    from sage.interview.quiz import _parse_grade

    raw = "I would grade this answer at score: 0.42 because of missing details."
    g = _parse_grade(raw)
    assert g.score == 0.42
    assert "could not parse" in g.feedback
