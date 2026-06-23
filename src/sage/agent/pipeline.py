"""Newsletter agent orchestrator.

Steps per message: secrets-scan → extract → classify → dedup → write.
Per-message decisions are appended to `pending/<YYYY-MM-DD>/_audit.jsonl`.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from rich.console import Console
from rich.table import Table

from sage.agent import classifier, dedup as dedup_mod, extractor, writer
from sage.agent.gmail_client import FakeGmailClient, GmailClient, GmailMessage, RealGmailClient
from sage.config import settings
from sage.guardrails import secrets
from sage.llm import LLMProvider
from sage.obs import metrics
from sage.obs.otel import log, span

console = Console()

_SINCE_RE = re.compile(r"^\d+[dhmw]$")


@dataclass
class MessageDecision:
    message_id: str
    sender: str
    subject: str
    outcome: str           # "secret" | "none" | "dup" | "merge" | "new" | "error"
    kb: str | None = None
    relevance: float | None = None
    interview_value: float | None = None
    dedup_max_score: float | None = None
    written_to: str | None = None
    reason: str = ""


@dataclass
class RunSummary:
    fetched: int = 0
    decisions: list[MessageDecision] = field(default_factory=list)

    @property
    def by_outcome(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for d in self.decisions:
            out[d.outcome] = out.get(d.outcome, 0) + 1
        return out


def _build_query(base: str, since: str) -> str:
    if not _SINCE_RE.match(since):
        raise ValueError(f"Invalid --since '{since}'. Examples: 1d, 6h, 3d")
    parts = [(base or "").strip(), f"newer_than:{since}"]
    return " ".join(p for p in parts if p)


def process_message(
    msg: GmailMessage,
    *,
    llm: LLMProvider | None = None,
    embed_fn: Callable | None = None,
    qdrant=None,
    run_date: str,
    dry_run: bool = False,
) -> MessageDecision:
    decision = MessageDecision(
        message_id=msg.id,
        sender=msg.sender,
        subject=msg.subject,
        outcome="error",
    )

    with span("agent.process_message", message_id=msg.id):
        # 1. Secrets scan on the raw HTML before any LLM call sees it.
        sec = secrets.scan(msg.html_body or msg.text_body or "")
        if sec.blocked:
            metrics.guardrail_blocks().add(
                1, {"guardrail": "secrets", "reason": sec.reason or "unknown"}
            )
            decision.outcome = "secret"
            decision.reason = f"secrets:{sec.reason}"
            log().warning("agent.secrets_detected message_id=%s reason=%s", msg.id, sec.reason)
            return decision

        # 2. Extract clean markdown.
        with span("agent.extract"):
            extracted = extractor.extract(msg.html_body or "", fallback_text=msg.text_body or "")
        if not extracted.markdown.strip():
            decision.outcome = "none"
            decision.reason = "empty-content"
            return decision

        # 3. Classify.
        cls = classifier.classify(
            title=msg.subject or extracted.title,
            content=extracted.markdown,
            llm=llm,
        )
        decision.kb = cls.kb
        decision.relevance = cls.relevance
        decision.interview_value = cls.interview_value
        if not cls.accepted:
            decision.outcome = "none"
            decision.reason = (
                f"classifier(kb={cls.kb}, relevance={cls.relevance:.2f}, "
                f"interview_value={cls.interview_value:.2f}): {cls.reason}"
            )
            return decision

        # 4. Dedup.
        dr = dedup_mod.dedup(extracted.markdown, kb=cls.kb, embed_fn=embed_fn, qdrant=qdrant)
        decision.dedup_max_score = dr.max_score
        if dr.verdict == "duplicate":
            decision.outcome = "dup"
            decision.reason = f"near-dup vs {dr.similar[0][0] if dr.similar else '?'}"
            return decision

        # 5. Write (unless dry-run).
        if dry_run:
            decision.outcome = dr.verdict
            decision.reason = "dry-run"
            return decision

        out_path = writer.write_pending(
            title=msg.subject or extracted.title,
            markdown=extracted.markdown,
            sender=msg.sender,
            received_at=msg.received_at,
            classification=cls,
            dedup_result=dr,
            run_date=run_date,
        )
        decision.outcome = dr.verdict
        decision.written_to = str(out_path) if out_path else None
        return decision


def _audit_path(run_date: str) -> Path:
    p = settings.pending_dir / run_date / "_audit.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _print_summary(summary: RunSummary, dry_run: bool) -> None:
    table = Table(title=f"agent run — {len(summary.decisions)} processed (dry_run={dry_run})")
    table.add_column("outcome")
    table.add_column("count", justify="right")
    for outcome in ("new", "merge", "dup", "none", "secret", "error"):
        n = summary.by_outcome.get(outcome, 0)
        if n:
            table.add_row(outcome, str(n))
    console.print(table)


def run(
    *,
    since: str = "1d",
    max_messages: int = 50,
    dry_run: bool = False,
    client: GmailClient | None = None,
    llm: LLMProvider | None = None,
    embed_fn: Callable | None = None,
    qdrant=None,
    run_date: str | None = None,
) -> RunSummary:
    run_date = run_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    query = _build_query(settings.gmail_query, since)
    log().info("agent.run.start since=%s max=%d dry_run=%s", since, max_messages, dry_run)

    client = client or RealGmailClient(settings.gmail_credentials_path, settings.gmail_token_path)

    with span("agent.run", since=since, max_messages=max_messages, dry_run=dry_run):
        with span("agent.gmail_fetch"):
            messages = client.list_messages(query, max_messages)

        summary = RunSummary(fetched=len(messages))
        audit_path = None if dry_run else _audit_path(run_date)

        for msg in messages:
            try:
                decision = process_message(
                    msg,
                    llm=llm,
                    embed_fn=embed_fn,
                    qdrant=qdrant,
                    run_date=run_date,
                    dry_run=dry_run,
                )
            except Exception as e:
                decision = MessageDecision(
                    message_id=msg.id,
                    sender=msg.sender,
                    subject=msg.subject,
                    outcome="error",
                    reason=f"{type(e).__name__}: {e}",
                )
                log().exception("agent.process_failed message_id=%s", msg.id)

            summary.decisions.append(decision)
            metrics.agent_messages().add(1, {"outcome": decision.outcome})

            if audit_path is not None:
                with audit_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(decision), default=str) + "\n")

        _print_summary(summary, dry_run)
        return summary


__all__ = [
    "FakeGmailClient",
    "GmailMessage",
    "MessageDecision",
    "RunSummary",
    "process_message",
    "run",
]
