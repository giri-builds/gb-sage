"""Secret-token scanner for newsletter HTML/text (used in M7 agent pipeline).

Stricter than `pii.py`: when a known secret pattern matches, the calling
pipeline drops the entire message rather than redacting and continuing —
we don't want secret-laden source material persisted to the KB even with
placeholders, since context around the redaction may still be sensitive.

Pattern set is a strict subset of `pii.py`'s — only items unambiguously
indicative of a leaked credential.
"""
from __future__ import annotations

import re

from sage.guardrails import GuardrailResult

NAME = "secrets"

PATTERNS: list[tuple[str, str]] = [
    (r"\bAKIA[0-9A-Z]{16}\b", "aws-access-key"),
    (r"\baws_secret_access_key\s*=\s*['\"]?[A-Za-z0-9/+=]{40}['\"]?", "aws-secret"),
    (r"\bghp_[A-Za-z0-9]{36}\b", "github-token"),
    (r"\bgho_[A-Za-z0-9]{36}\b", "github-oauth"),
    (r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b", "anthropic-key"),
    (r"\bsk-[A-Za-z0-9]{20,}\b", "openai-key"),
    (r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b", "slack-token"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private-key-block"),
    (r"\bglpat-[A-Za-z0-9_\-]{20,}\b", "gitlab-token"),
    (r"\bnpm_[A-Za-z0-9]{36}\b", "npm-token"),
]

_COMPILED: list[tuple[re.Pattern, str]] = [
    (re.compile(pat), label) for pat, label in PATTERNS
]


def scan(text: str) -> GuardrailResult:
    if not text:
        return GuardrailResult(name=NAME, blocked=False)
    findings: list[str] = []
    for pattern, label in _COMPILED:
        if pattern.search(text):
            findings.append(label)
    if findings:
        return GuardrailResult(
            name=NAME,
            blocked=True,
            reason=",".join(findings),
            details={"findings": findings},
        )
    return GuardrailResult(name=NAME, blocked=False)
