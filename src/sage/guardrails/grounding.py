"""Citation-grounding check for LLM output.

The system prompt instructs the model to cite every claim with `[Source: <rel_path>]`.
This module verifies that:

1. If retrieval returned chunks, the answer must include at least one valid
   `[Source: ...]` citation pointing to one of the retrieved paths.
2. If retrieval returned NO chunks, the answer is allowed to be a polite
   "I don't have that in the indexed KB yet" — no citation required.

`blocked=True` here is advisory: the chat orchestrator records the result
as a metric but still returns the answer (with a warning banner). For the
newsletter agent (M7), grounding is enforced more strictly.
"""
from __future__ import annotations

import re

from sage.guardrails import GuardrailResult

NAME = "grounding"

CITATION_RE = re.compile(r"\[Source:\s*([^\]]+?)\s*\]", re.IGNORECASE)


def check(answer: str, retrieved_paths: list[str]) -> GuardrailResult:
    if not answer:
        return GuardrailResult(name=NAME, blocked=True, reason="empty-answer")

    citations = [m.group(1).strip() for m in CITATION_RE.finditer(answer)]

    if not retrieved_paths:
        return GuardrailResult(
            name=NAME,
            blocked=False,
            reason="no-context-retrieved",
            details={"citations": citations},
        )

    if not citations:
        return GuardrailResult(
            name=NAME,
            blocked=True,
            reason="missing-citations",
            details={"retrieved_count": len(retrieved_paths)},
        )

    valid_set = set(retrieved_paths)
    invalid = [c for c in citations if c not in valid_set]
    if invalid and len(invalid) == len(citations):
        return GuardrailResult(
            name=NAME,
            blocked=True,
            reason="hallucinated-citations",
            details={"invalid": invalid, "valid_options": sorted(valid_set)},
        )

    return GuardrailResult(
        name=NAME,
        blocked=False,
        details={"citations": citations, "invalid": invalid},
    )
