"""Frontmatter-prefixed markdown writer for the pending review queue."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from sage.agent.classifier import ClassifyResult
from sage.agent.dedup import DedupResult
from sage.config import settings

_SLUG_RE = re.compile(r"[^a-z0-9\-]+")
_MULTI_DASH = re.compile(r"-+")


def slugify(text: str, max_len: int = 80) -> str:
    s = text.lower().strip()
    s = _SLUG_RE.sub("-", s)
    s = _MULTI_DASH.sub("-", s).strip("-")
    return (s[:max_len] or "untitled").strip("-")


def _yaml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_yaml_value(x) for x in v) + "]"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def _frontmatter(d: dict) -> str:
    lines = ["---"]
    for k, v in d.items():
        lines.append(f"{k}: {_yaml_value(v)}")
    lines.append("---\n")
    return "\n".join(lines)


def _target_dir(kb: str, verdict: str, run_date: str) -> Path:
    base = settings.pending_dir / run_date / kb
    if verdict == "merge":
        base = base / "_merge"
    return base


def write_pending(
    *,
    title: str,
    markdown: str,
    sender: str,
    received_at: datetime,
    classification: ClassifyResult,
    dedup_result: DedupResult,
    source_url: str = "",
    run_date: str | None = None,
) -> Path | None:
    """Write a pending review entry. Returns None if the verdict is 'duplicate'."""
    if dedup_result.verdict == "duplicate":
        return None

    run_date = run_date or datetime.utcnow().strftime("%Y-%m-%d")
    target_dir = _target_dir(classification.kb, dedup_result.verdict, run_date)
    target_dir.mkdir(parents=True, exist_ok=True)

    base_slug = slugify(title)
    out_path = target_dir / f"{base_slug}.md"
    suffix = 1
    while out_path.exists():
        out_path = target_dir / f"{base_slug}-{suffix}.md"
        suffix += 1

    fm = {
        "title": title,
        "source_url": source_url,
        "sender": sender,
        "received_at": received_at.isoformat(),
        "kb": classification.kb,
        "classifier_score": round(classification.relevance, 3),
        "interview_value": round(classification.interview_value, 3),
        "signals": classification.signals,
        "reason": classification.reason,
        "dedup_verdict": dedup_result.verdict,
        "dedup_max_score": round(dedup_result.max_score, 3),
        "similar_paths": [p for p, _ in dedup_result.similar],
        "sage_status": "pending",
    }

    out_path.write_text(_frontmatter(fm) + markdown + "\n", encoding="utf-8")
    return out_path
