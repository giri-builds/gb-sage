from datetime import datetime, timezone

import pytest

from sage.agent.classifier import ClassifyResult
from sage.agent.dedup import DedupResult
from sage.agent.writer import _frontmatter, slugify, write_pending


def test_slugify_basic():
    assert slugify("Production RAG Patterns!") == "production-rag-patterns"
    assert slugify("Why MMR matters: a deep dive") == "why-mmr-matters-a-deep-dive"
    assert slugify("    spaces    everywhere    ") == "spaces-everywhere"
    assert slugify("") == "untitled"
    assert slugify("...,,,!!!") == "untitled"


def test_slugify_truncates():
    long_title = "x " * 200
    assert len(slugify(long_title)) <= 80


def test_frontmatter_format():
    fm = _frontmatter({"a": "v", "n": 5, "lst": ["x", "y"]})
    assert fm.startswith("---\n")
    assert fm.endswith("---\n\n") or fm.endswith("---\n")
    assert 'a: "v"' in fm
    assert "n: 5" in fm
    assert 'lst: ["x", "y"]' in fm


@pytest.fixture
def patched_pending(monkeypatch, tmp_path):
    from sage.config import settings

    monkeypatch.setattr(settings, "pending_dir", tmp_path / "pending")
    return tmp_path / "pending"


def test_writes_new_file_to_kb_root(patched_pending):
    cls = ClassifyResult(kb="ai", relevance=0.9, interview_value=0.7, signals=["rag"], reason="x")
    dr = DedupResult(verdict="new", max_score=0.5, similar=[("rag/intro.md", 0.5)])
    out = write_pending(
        title="Production RAG Patterns",
        markdown="# body\n\ncontent here",
        sender="news@example.com",
        received_at=datetime(2026, 6, 20, tzinfo=timezone.utc),
        classification=cls,
        dedup_result=dr,
        run_date="2026-06-20",
    )
    assert out is not None
    assert out.parent == patched_pending / "2026-06-20" / "ai"
    assert out.name == "production-rag-patterns.md"
    text = out.read_text()
    assert text.startswith("---\n")
    assert "kb: \"ai\"" in text
    assert "dedup_verdict: \"new\"" in text
    assert "content here" in text


def test_merge_verdict_routes_to_merge_subdir(patched_pending):
    cls = ClassifyResult(kb="data", relevance=0.8, interview_value=0.5)
    dr = DedupResult(verdict="merge", max_score=0.85, similar=[("kafka/basics.md", 0.85)])
    out = write_pending(
        title="Kafka exactly-once revisited",
        markdown="content",
        sender="x@y",
        received_at=datetime(2026, 6, 20, tzinfo=timezone.utc),
        classification=cls,
        dedup_result=dr,
        run_date="2026-06-20",
    )
    assert out is not None
    assert out.parent == patched_pending / "2026-06-20" / "data" / "_merge"


def test_duplicate_skips_write(patched_pending):
    cls = ClassifyResult(kb="ai", relevance=0.9, interview_value=0.7)
    dr = DedupResult(verdict="duplicate", max_score=0.95, similar=[("rag/intro.md", 0.95)])
    out = write_pending(
        title="Same as before",
        markdown="content",
        sender="x@y",
        received_at=datetime(2026, 6, 20, tzinfo=timezone.utc),
        classification=cls,
        dedup_result=dr,
        run_date="2026-06-20",
    )
    assert out is None
    assert not (patched_pending / "2026-06-20").exists()


def test_filename_collision_appends_suffix(patched_pending):
    cls = ClassifyResult(kb="ai", relevance=0.9, interview_value=0.7)
    dr = DedupResult(verdict="new", max_score=0.5)
    args = dict(
        markdown="content",
        sender="x@y",
        received_at=datetime(2026, 6, 20, tzinfo=timezone.utc),
        classification=cls,
        dedup_result=dr,
        run_date="2026-06-20",
    )
    out1 = write_pending(title="Same title", **args)
    out2 = write_pending(title="Same title", **args)
    out3 = write_pending(title="Same title", **args)
    assert out1.name == "same-title.md"
    assert out2.name == "same-title-1.md"
    assert out3.name == "same-title-2.md"
