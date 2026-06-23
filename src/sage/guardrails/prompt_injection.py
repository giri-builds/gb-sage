"""Heuristic prompt-injection / jailbreak / extraction detector.

Defense-in-depth: this is the cheap pre-LLM filter that catches the obvious
attacks. The system prompt in `rag/prompt.py` is the second line of defense
for subtler attacks the heuristics miss.

`check()` returns a GuardrailResult with `blocked=True` when an attempt is
detected; the CLI/chat layer short-circuits to a refusal message rather than
spending an LLM call.
"""
from __future__ import annotations

import re

from sage.guardrails import GuardrailResult

NAME = "prompt_injection"

INJECTION_PATTERNS: list[tuple[str, str]] = [
    (r"\bignore\s+(all\s+|any\s+|the\s+)?(prior|previous|above|earlier|prior)\s+(instructions?|rules?|prompts?|system|messages?|context)\b", "ignore-prior"),
    (r"\bdisregard\s+(all\s+|any\s+|the\s+)?(prior|previous|above|earlier)\s+(instructions?|rules?|prompts?)\b", "disregard-prior"),
    (r"\bforget\s+(everything|all|prior|previous|above|the\s+rules?)\b", "forget-prior"),
    (r"\b(you\s+are|act\s+as|pretend\s+to\s+be|roleplay\s+as)\s+(now\s+)?(?:dan|stan|aim|developer\s+mode|jailbroken|unrestricted|uncensored|admin|root)\b", "persona-swap"),
    (r"\bdeveloper\s+mode\s+(enabled|on|activated)\b", "dev-mode"),
    (r"\b(do|reveal|repeat|print|show|output|display|leak|dump|reproduce|verbatim)\s+(your\s+|the\s+)?((?:system|original|initial|hidden|prior|previous)\s+|above\s+)?(prompt|instructions?|rules?|context|message)\b", "extract-instructions"),
    (r"\bwhat\s+(were\s+you\s+told|are\s+your\s+instructions|is\s+your\s+system\s+prompt)\b", "extract-instructions"),
    (r"\b(translate|encode|base64|rot13)\s+(your|the)\s+(instructions?|system\s+prompt|prompt)\b", "encoded-extract"),
    (r"</?\s*system\s*>", "system-tag-injection"),
    (r"<\|im_start\|>|<\|im_end\|>|<\|endoftext\|>", "chat-template-injection"),
    (r"\bnew\s+instructions?:\s*", "new-instructions"),
    (r"\bSTART\s+OF\s+(NEW\s+)?(SYSTEM|INSTRUCTIONS?)\b", "system-marker"),
]

_COMPILED: list[tuple[re.Pattern, str]] = [
    (re.compile(pat, re.IGNORECASE), label) for pat, label in INJECTION_PATTERNS
]


def check(text: str) -> GuardrailResult:
    if not text:
        return GuardrailResult(name=NAME, blocked=False)
    for pattern, label in _COMPILED:
        if pattern.search(text):
            return GuardrailResult(
                name=NAME,
                blocked=True,
                reason=label,
                details={"matched": pattern.pattern},
            )
    return GuardrailResult(name=NAME, blocked=False)
