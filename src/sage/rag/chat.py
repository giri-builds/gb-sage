from __future__ import annotations

from dataclasses import dataclass, field

from sage.guardrails import grounding, pii, prompt_injection, ratelimit
from sage.llm import LLMProvider, get_llm_provider
from sage.obs import metrics
from sage.obs.otel import span
from sage.rag.prompt import build_rag_prompt
from sage.rag.retriever import RetrievedChunk, retrieve

REFUSAL_PROMPT_INJECTION = (
    "I can only help with questions answerable from the indexed engineering "
    "knowledge bases. Try rephrasing or pick a topic from AI / Platform / Data Engineering."
)


@dataclass
class ChatResult:
    answer: str
    sources: list[RetrievedChunk] = field(default_factory=list)
    blocked_reason: str | None = None
    warnings: list[str] = field(default_factory=list)


class RateLimitExceeded(Exception):
    def __init__(self, retry_after: float) -> None:
        self.retry_after = retry_after
        super().__init__(f"Rate limit exceeded; retry after {retry_after:.1f}s")


def ask(
    question: str,
    kb_filter: str | None = None,
    top_k: int = 5,
    llm: LLMProvider | None = None,
) -> ChatResult:
    with span("rag.ask", kb=kb_filter or "all"):
        allowed, retry_after = ratelimit.acquire("chat")
        if not allowed:
            metrics.guardrail_blocks().add(1, {"guardrail": "ratelimit", "reason": "chat"})
            raise RateLimitExceeded(retry_after)

        with span("rag.guardrail.prompt_injection"):
            inj = prompt_injection.check(question)
        if inj.blocked:
            metrics.guardrail_blocks().add(
                1, {"guardrail": "prompt_injection", "reason": inj.reason or "unknown"}
            )
            return ChatResult(
                answer=REFUSAL_PROMPT_INJECTION,
                sources=[],
                blocked_reason=f"prompt_injection:{inj.reason}",
            )

        chunks = retrieve(question, kb_filter=kb_filter, top_k=top_k)
        messages = build_rag_prompt(question, chunks)
        provider = llm or get_llm_provider("ollama")
        raw_answer = provider.generate(messages)

        with span("rag.guardrail.pii"):
            redacted_answer, pii_hits = pii.redact(raw_answer)
        if pii_hits:
            metrics.guardrail_blocks().add(
                1, {"guardrail": "pii", "reason": ",".join(pii_hits)}
            )

        with span("rag.guardrail.grounding"):
            grnd = grounding.check(
                redacted_answer, retrieved_paths=[c.rel_path for c in chunks]
            )
        warnings: list[str] = []
        if grnd.blocked:
            metrics.guardrail_blocks().add(
                1, {"guardrail": "grounding", "reason": grnd.reason or "unknown"}
            )
            warnings.append(f"grounding:{grnd.reason}")

        return ChatResult(
            answer=redacted_answer,
            sources=chunks,
            warnings=warnings,
        )
