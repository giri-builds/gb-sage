"""Regex-based PII + secret-token redactor.

Scope: catch obvious leaks in user queries (for safe logging) and in LLM
output (defense vs. hallucinated PII / secret tokens). For deeper coverage,
swap in `presidio-analyzer` later — same `redact()` interface.

Note: this module deliberately overlaps with `secrets.py`. PII redaction
fires on RAG output (lightweight, low-volume); the secrets scanner runs
on raw newsletter HTML in the agent path (M7) and uses a stricter
detect-or-drop policy.
"""
from __future__ import annotations

import re

from sage.guardrails import GuardrailResult

NAME = "pii"

PATTERNS: list[tuple[str, str]] = [
    (r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", "email"),
    (r"\b\d{3}-\d{2}-\d{4}\b", "ssn"),
    (r"\b(?:\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}\b", "phone"),
    (r"\bAKIA[0-9A-Z]{16}\b", "aws-access-key"),
    (r"\b(?:ASIA|AGPA|AROA|AIPA|ANPA|ANVA|AIDA)[0-9A-Z]{16}\b", "aws-key"),
    (r"\baws_secret_access_key\s*=\s*['\"]?[A-Za-z0-9/+=]{40}['\"]?", "aws-secret"),
    (r"\bghp_[A-Za-z0-9]{36}\b", "github-token"),
    (r"\bgho_[A-Za-z0-9]{36}\b", "github-oauth"),
    (r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b", "anthropic-key"),
    (r"\bsk-[A-Za-z0-9]{20,}\b", "openai-key"),
    (r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b", "slack-token"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private-key-block"),
]

_COMPILED: list[tuple[re.Pattern, str]] = [
    (re.compile(pat, re.IGNORECASE if "private-key" not in label else 0), label)
    for pat, label in PATTERNS
]


def redact(text: str) -> tuple[str, list[str]]:
    """Replace each match with `[REDACTED:<type>]`. Returns (redacted_text, hits)."""
    if not text:
        return text, []
    hits: list[str] = []
    out = text
    for pattern, label in _COMPILED:
        if pattern.search(out):
            hits.append(label)
            out = pattern.sub(f"[REDACTED:{label}]", out)
    return out, hits


def check(text: str) -> GuardrailResult:
    """Reports findings without mutating; caller decides whether to redact."""
    _, hits = redact(text)
    return GuardrailResult(
        name=NAME,
        blocked=False,
        reason=",".join(hits) if hits else None,
        details={"hits": hits},
    )
