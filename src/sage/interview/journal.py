"""Append-only JSONL journal of every quiz/verify interaction.

Stored at `~/.sage/journal.jsonl`. The CLI commands `sage quiz`, `sage verify`,
and `sage journal review` are the only writers/readers. Format is one JSON
object per line; we never rewrite or compact.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sage.config import settings
from sage.obs import metrics


@dataclass
class JournalEntry:
    timestamp: str  # ISO-8601 UTC
    mode: str       # "quiz-flash" | "quiz-socratic" | "quiz-mock" | "verify"
    kb: str | None
    topic: str | None
    question: str
    your_answer: str | None
    kb_answer: str
    score: float | None        # 0.0–1.0 for quiz; None for verify
    sources: list[str] = field(default_factory=list)
    notes: str | None = None


def journal_path() -> Path:
    p = Path.home() / ".sage" / "journal.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def append(entry: JournalEntry) -> None:
    line = json.dumps(asdict(entry), ensure_ascii=False)
    with journal_path().open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    metrics.journal_entries().add(1, {"mode": entry.mode})


_DURATION_RE = re.compile(r"^(\d+)([dhmw])$")


def parse_since(s: str) -> timedelta:
    """Parse '30d', '24h', '15m', '2w' into a timedelta."""
    m = _DURATION_RE.match(s.strip())
    if not m:
        raise ValueError(f"Invalid --since value '{s}'. Examples: 30d, 24h, 15m, 2w")
    n, unit = int(m.group(1)), m.group(2)
    return {
        "m": timedelta(minutes=n),
        "h": timedelta(hours=n),
        "d": timedelta(days=n),
        "w": timedelta(weeks=n),
    }[unit]


def load_since(since: str) -> list[JournalEntry]:
    cutoff = datetime.now(timezone.utc) - parse_since(since)
    if not journal_path().exists():
        return []
    out: list[JournalEntry] = []
    with journal_path().open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                ts = datetime.fromisoformat(obj["timestamp"])
                if ts >= cutoff:
                    out.append(JournalEntry(**obj))
            except (json.JSONDecodeError, KeyError, ValueError):
                continue
    return out


def review(since: str = "30d") -> Path:
    """Aggregate journal entries by topic/kb and write a study report under pending/."""
    entries = load_since(since)
    out_dir = settings.pending_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_path = out_dir / f"journal-review-{today}.md"

    if not entries:
        out_path.write_text(
            f"# Journal review — {today}\n\nNo entries in the last {since}. "
            "Run `sage quiz` or `sage verify` to start logging.\n",
            encoding="utf-8",
        )
        return out_path

    # Group by (kb, topic) — fall back to kb-only when topic is None.
    buckets: dict[tuple[str, str], list[JournalEntry]] = defaultdict(list)
    verifies: list[JournalEntry] = []
    for e in entries:
        if e.mode == "verify":
            verifies.append(e)
            continue
        key = (e.kb or "?", e.topic or "(no-topic)")
        buckets[key].append(e)

    rows: list[tuple[str, str, int, float]] = []
    for (kb, topic), es in buckets.items():
        scored = [e.score for e in es if e.score is not None]
        if not scored:
            continue
        rows.append((kb, topic, len(scored), sum(scored) / len(scored)))
    rows.sort(key=lambda r: (r[3], -r[2]))  # weakest first, then most-attempted

    lines: list[str] = [
        f"# Journal review — {today}",
        "",
        f"Window: last {since}.  Quiz attempts: "
        f"{sum(len(es) for es in buckets.values())}.  Verifies: {len(verifies)}.",
        "",
        "## Topics by mean score (weakest first)",
        "",
        "| KB | Topic | Attempts | Mean score |",
        "| --- | --- | ---: | ---: |",
    ]
    for kb, topic, n, mean in rows:
        lines.append(f"| {kb} | {topic} | {n} | {mean:.2f} |")

    weakest = [r for r in rows if r[3] < 0.6][:3]
    if weakest:
        lines += ["", "## Suggested study focus", ""]
        for kb, topic, n, mean in weakest:
            lines.append(f"- **{kb} / {topic}** — mean {mean:.2f} over {n} attempts")

    if verifies:
        lines += ["", "## Recent cross-verifications", ""]
        for e in verifies[-10:]:
            lines.append(f"- _{e.timestamp}_  **Q:** {e.question}")
            if e.sources:
                lines.append(f"  - sources: {', '.join(e.sources[:3])}")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
