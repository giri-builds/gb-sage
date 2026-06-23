"""Guardrails: prompt-injection, PII, grounding, secrets, rate-limit.

Each module exposes a focused, testable function. Wired into
`rag.chat.ask` and (in M7) `agent.pipeline.run`.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class GuardrailResult:
    name: str
    blocked: bool
    reason: str | None = None
    details: dict = field(default_factory=dict)
