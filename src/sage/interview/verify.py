"""Cross-verify a single (real-world) question against the indexed KBs.

Reuses the chat pipeline (incl. all guardrails) for the grounded answer, then
asks the LLM what a strong interview answer would also mention beyond what's
already in the answer — still constrained to the retrieved context.

Always appends a journal entry so post-interview gaps accumulate.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from sage.interview import journal as J
from sage.llm import get_llm_provider
from sage.obs.otel import span
from sage.rag.chat import RateLimitExceeded, ask
from sage.rag.retriever import RetrievedChunk

console = Console()

EXPAND_PROMPT = """A candidate just answered the interview question below using only the retrieved source material. The answer is correct as far as it goes. Read both the answer AND the source material, then list 3-5 ADDITIONAL points a strong candidate would also mention — drawn ONLY from the source material, not from outside knowledge. Be terse: one bullet per point, with a `[Source: <rel_path>]` citation each.

QUESTION: {question}

CANDIDATE ANSWER (already given):
{answer}

SOURCE MATERIAL:
{context}

ADDITIONAL POINTS A STRONG ANSWER WOULD ALSO MENTION:"""


@dataclass
class VerifyResult:
    answer: str
    additional_points: str
    sources: list[RetrievedChunk] = field(default_factory=list)
    blocked_reason: str | None = None
    warnings: list[str] = field(default_factory=list)


def run(question: str, my_answer: str | None = None, kb_filter: str | None = None) -> VerifyResult:
    with span("interview.verify", kb=kb_filter or "all"):
        try:
            chat_result = ask(question, kb_filter=kb_filter, top_k=5)
        except RateLimitExceeded:
            raise

        if chat_result.blocked_reason:
            return VerifyResult(
                answer=chat_result.answer,
                additional_points="",
                sources=chat_result.sources,
                blocked_reason=chat_result.blocked_reason,
                warnings=chat_result.warnings,
            )

        provider = get_llm_provider("ollama")
        with span("interview.verify.expand"):
            context_text = "\n\n".join(
                f"[Source: {c.rel_path}]\n{c.text}" for c in chat_result.sources
            )
            additional = provider.generate(
                [
                    {
                        "role": "user",
                        "content": EXPAND_PROMPT.format(
                            question=question,
                            answer=chat_result.answer,
                            context=context_text,
                        ),
                    }
                ]
            ).strip()

        J.append(
            J.JournalEntry(
                timestamp=J.now_iso(),
                mode="verify",
                kb=kb_filter,
                topic=None,
                question=question,
                your_answer=my_answer,
                kb_answer=chat_result.answer,
                score=None,
                sources=[c.rel_path for c in chat_result.sources],
                notes=additional[:500] if additional else None,
            )
        )

        return VerifyResult(
            answer=chat_result.answer,
            additional_points=additional,
            sources=chat_result.sources,
            warnings=chat_result.warnings,
        )


def render(result: VerifyResult) -> None:
    if result.blocked_reason:
        console.print(
            Panel(result.answer, title=f"refused — {result.blocked_reason}", border_style="yellow")
        )
        return

    console.print(Panel(Markdown(result.answer), title="grounded answer", border_style="green"))

    if result.additional_points:
        console.print(
            Panel(
                Markdown(result.additional_points),
                title="what a strong interview answer would also mention",
                border_style="magenta",
            )
        )

    if result.sources:
        console.print("\n[bold]deeper reading[/bold]")
        seen: set[str] = set()
        for s in result.sources:
            if s.rel_path in seen:
                continue
            seen.add(s.rel_path)
            heading = f" — {s.heading}" if s.heading else ""
            console.print(f"  [cyan]{s.kb}[/cyan]/{s.rel_path}{heading}")

    if result.warnings:
        console.print(f"\n[yellow]warnings:[/yellow] {', '.join(result.warnings)}")
