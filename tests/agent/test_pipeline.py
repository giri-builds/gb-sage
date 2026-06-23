import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from sage.agent.gmail_client import FakeGmailClient, GmailMessage
from sage.agent.pipeline import run
from sage.agent.classifier import ClassifyResult


# ---------- Fakes ----------


class StubLLM:
    """Returns canned responses keyed by which prompt token is present."""

    def __init__(self, classify_response: str = "") -> None:
        self.classify_response = classify_response
        self.calls: list[str] = []

    def generate(self, messages):
        prompt = messages[0]["content"]
        self.calls.append(prompt[:80])
        if "ARTICLE TITLE" in prompt or "newsletter article" in prompt:
            return self.classify_response
        return ""


class StubQdrant:
    """Returns canned similarity scores."""

    def __init__(self, max_score: float, rel_path: str = "rag/intro.md") -> None:
        self.max_score = max_score
        self.rel_path = rel_path
        self.calls: list[str] = []

    def query_points(self, *, collection_name, query, limit, with_payload, **kw):
        self.calls.append(collection_name)

        class _Point:
            def __init__(self, score, payload):
                self.score = score
                self.payload = payload

        class _Result:
            pass

        result = _Result()
        result.points = [_Point(self.max_score, {"rel_path": self.rel_path})]
        return result


def _embed_stub(texts):
    return np.zeros((len(texts), 384), dtype=np.float32)


# ---------- Fixtures ----------


@pytest.fixture
def patched_pending(monkeypatch, tmp_path):
    from sage.config import settings

    monkeypatch.setattr(settings, "pending_dir", tmp_path / "pending")
    return tmp_path / "pending"


def _msg(
    *,
    mid: str = "m1",
    sender: str = "news@example.com",
    subject: str = "Production RAG patterns",
    html: str = "",
    text: str = "",
) -> GmailMessage:
    if not html:
        html = (
            f"<html><body><h1>{subject}</h1>"
            f"<p>Most teams under-rerank. Here's a deep dive into MMR + cross-encoder rerankers, "
            f"with eval data from a real production system.</p>"
            f"<p>We use bge-small for retrieval and rerank with cohere-rerank-3.</p>"
            f"</body></html>"
        )
    return GmailMessage(
        id=mid,
        sender=sender,
        subject=subject,
        received_at=datetime(2026, 6, 20, tzinfo=timezone.utc),
        html_body=html,
        text_body=text,
    )


# ---------- Tests ----------


def test_secret_in_html_drops_message(patched_pending):
    """A leaked AWS key in the body should drop the message before any LLM call."""
    html = (
        "<html><body><h1>RAG patterns</h1>"
        "<p>Setup: AKIAIOSFODNN7EXAMPLE is your access key. "
        "More content here that would otherwise be useful.</p>"
        "</body></html>"
    )
    client = FakeGmailClient([_msg(html=html)])
    llm = StubLLM(classify_response='{"kb":"ai","relevance":0.9,"interview_value":0.7,"signals":[],"reason":"x"}')

    summary = run(
        since="1d",
        max_messages=10,
        client=client,
        llm=llm,
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.0),
        run_date="2026-06-20",
    )

    assert summary.fetched == 1
    assert summary.by_outcome["secret"] == 1
    assert llm.calls == []  # never called the LLM
    # No file should be written
    assert not list(patched_pending.rglob("*.md"))


def test_classifier_kb_none_marks_outcome_none(patched_pending):
    client = FakeGmailClient([_msg()])
    llm = StubLLM(classify_response='{"kb":"none","relevance":0.1,"interview_value":0.1,"signals":[],"reason":"off-topic"}')

    summary = run(
        since="1d",
        max_messages=10,
        client=client,
        llm=llm,
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.0),
        run_date="2026-06-20",
    )
    assert summary.by_outcome["none"] == 1
    assert not list(patched_pending.rglob("*.md"))


def test_novel_message_writes_to_pending(patched_pending):
    client = FakeGmailClient([_msg()])
    llm = StubLLM(
        classify_response='{"kb":"ai","relevance":0.85,"interview_value":0.75,"signals":["rag-eval","reranker"],"reason":"production RAG patterns"}'
    )

    summary = run(
        since="1d",
        max_messages=10,
        client=client,
        llm=llm,
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.5),  # below merge threshold
        run_date="2026-06-20",
    )

    assert summary.by_outcome.get("new") == 1
    files = list((patched_pending / "2026-06-20" / "ai").glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text()
    assert text.startswith("---\n")
    assert "Production RAG patterns" in text
    assert "rag-eval" in text
    audit = (patched_pending / "2026-06-20" / "_audit.jsonl").read_text().strip().splitlines()
    assert len(audit) == 1
    assert json.loads(audit[0])["outcome"] == "new"


def test_near_duplicate_drops_silently(patched_pending):
    client = FakeGmailClient([_msg()])
    llm = StubLLM(
        classify_response='{"kb":"ai","relevance":0.9,"interview_value":0.8,"signals":[],"reason":"x"}'
    )
    summary = run(
        since="1d",
        max_messages=10,
        client=client,
        llm=llm,
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.95),  # >= 0.92 → duplicate
        run_date="2026-06-20",
    )
    assert summary.by_outcome.get("dup") == 1
    assert not list((patched_pending / "2026-06-20" / "ai").glob("*.md"))


def test_merge_candidate_routes_to_merge_dir(patched_pending):
    client = FakeGmailClient([_msg()])
    llm = StubLLM(
        classify_response='{"kb":"ai","relevance":0.9,"interview_value":0.7,"signals":[],"reason":"x"}'
    )
    summary = run(
        since="1d",
        max_messages=10,
        client=client,
        llm=llm,
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.85),  # 0.78 <= score < 0.92 → merge
        run_date="2026-06-20",
    )
    assert summary.by_outcome.get("merge") == 1
    files = list((patched_pending / "2026-06-20" / "ai" / "_merge").glob("*.md"))
    assert len(files) == 1


def test_dry_run_skips_writes(patched_pending):
    client = FakeGmailClient([_msg()])
    llm = StubLLM(
        classify_response='{"kb":"ai","relevance":0.9,"interview_value":0.7,"signals":[],"reason":"x"}'
    )
    summary = run(
        since="1d",
        max_messages=10,
        dry_run=True,
        client=client,
        llm=llm,
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.5),
        run_date="2026-06-20",
    )
    assert summary.by_outcome.get("new") == 1
    assert not list(patched_pending.rglob("*.md"))
    assert not (patched_pending / "2026-06-20" / "_audit.jsonl").exists()


def test_query_includes_since_and_label(monkeypatch):
    from sage.agent.pipeline import _build_query
    from sage.config import settings

    monkeypatch.setattr(settings, "gmail_query", "label:newsletters")
    q = _build_query(settings.gmail_query, "6h")
    assert q == "label:newsletters newer_than:6h"

    q2 = _build_query("", "1d")
    assert q2 == "newer_than:1d"


def test_invalid_since_raises():
    from sage.agent.pipeline import _build_query

    with pytest.raises(ValueError):
        _build_query("", "yesterday")


def test_pipeline_continues_after_per_message_error(patched_pending):
    """If one message blows up, subsequent ones still process."""

    class FlakyLLM:
        def __init__(self):
            self.n = 0

        def generate(self, messages):
            self.n += 1
            if self.n == 1:
                raise RuntimeError("simulated LLM outage")
            return '{"kb":"ai","relevance":0.9,"interview_value":0.7,"signals":[],"reason":"x"}'

    client = FakeGmailClient([_msg(mid="m1"), _msg(mid="m2", subject="Second message")])
    summary = run(
        since="1d",
        max_messages=10,
        client=client,
        llm=FlakyLLM(),
        embed_fn=_embed_stub,
        qdrant=StubQdrant(0.5),
        run_date="2026-06-20",
    )
    assert summary.fetched == 2
    assert summary.by_outcome.get("error") == 1
    assert summary.by_outcome.get("new") == 1
