"""LLM-driven classification for newsletter content.

Returns a structured verdict: which KB (if any), how relevant, and how
useful for AI Engineer interviews at product-based companies.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sage.llm import LLMProvider, get_llm_provider
from sage.obs.otel import span

CLASSIFY_PROMPT = """You evaluate whether a newsletter article should be indexed into one of three engineering knowledge bases used for AI Engineer interview prep at PRODUCT-BASED companies.

KBs:
- "ai" — AI / ML / LLM engineering: RAG, agents, embeddings, fine-tuning, evaluation, LLMOps, prompt engineering, MCP, AI system design.
- "platform" — Platform engineering: Airflow, Kubernetes (EKS / ACI), Terraform, observability, multi-tenancy, HA / DR.
- "data" — Data engineering: Spark, SQL, Iceberg, Delta, Kafka, lakehouse, streaming, data quality, governance.
- "none" — Not relevant to any of the three.

ARTICLE TITLE: {title}

ARTICLE CONTENT (truncated):
{content}

Score on:
- relevance (0.0-1.0): how clearly the article belongs to the chosen KB.
- interview_value (0.0-1.0): how useful for AI Engineer interviews at product-based companies. Bias UP for: system-design depth, RAG / eval patterns, agent architectures, LLMOps, fine-tuning lessons, production incident retrospectives, scaling tradeoffs. Bias DOWN for: vendor announcements, conference recaps, beginner tutorials, opinion pieces, marketing.

Return ONLY this JSON, no preamble:
{{
  "kb": "ai" | "platform" | "data" | "none",
  "relevance": <number 0.0-1.0>,
  "interview_value": <number 0.0-1.0>,
  "signals": ["short tags like 'system-design', 'rag-eval', 'production-postmortem'"],
  "reason": "one-sentence explanation"
}}"""

VALID_KBS = {"ai", "platform", "data", "none"}


@dataclass
class ClassifyResult:
    kb: str
    relevance: float
    interview_value: float
    signals: list[str] = field(default_factory=list)
    reason: str = ""

    @property
    def accepted(self) -> bool:
        return (
            self.kb in {"ai", "platform", "data"}
            and self.relevance >= 0.6
            and self.interview_value >= 0.4
        )


def _clamp01(x) -> float:
    try:
        return max(0.0, min(1.0, float(x)))
    except (TypeError, ValueError):
        return 0.0


def _parse(raw: str) -> ClassifyResult:
    obj = None
    try:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            obj = json.loads(m.group(0))
    except (json.JSONDecodeError, ValueError):
        obj = None

    if not isinstance(obj, dict):
        return ClassifyResult(kb="none", relevance=0.0, interview_value=0.0, reason="parse-fail")

    kb = str(obj.get("kb", "none")).strip().lower()
    if kb not in VALID_KBS:
        kb = "none"
    signals = obj.get("signals", []) or []
    if not isinstance(signals, list):
        signals = [str(signals)]
    return ClassifyResult(
        kb=kb,
        relevance=_clamp01(obj.get("relevance", 0.0)),
        interview_value=_clamp01(obj.get("interview_value", 0.0)),
        signals=[str(s)[:50] for s in signals[:8]],
        reason=str(obj.get("reason", ""))[:280],
    )


MAX_CONTENT_CHARS = 6000


def classify(title: str, content: str, llm: LLMProvider | None = None) -> ClassifyResult:
    with span("agent.classify"):
        provider = llm or get_llm_provider("ollama")
        truncated = content[:MAX_CONTENT_CHARS]
        if len(content) > MAX_CONTENT_CHARS:
            truncated += "\n\n[...truncated]"
        raw = provider.generate(
            [
                {
                    "role": "user",
                    "content": CLASSIFY_PROMPT.format(title=title, content=truncated),
                }
            ]
        )
        return _parse(raw)
