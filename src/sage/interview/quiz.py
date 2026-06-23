"""Interactive Socratic drill against the indexed KBs.

Source-of-truth question generation: pick chunks from the target KB (semantic
search if --topic is given, otherwise random scroll), then ask the LLM to
generate one interview question per chunk for which the chunk is the answer.
The chunk text is the ground-truth grading rubric.

`flash` mode is one-shot per question. `socratic` adds a follow-up probe when
the score is low. `mock` opens $EDITOR for a longer system-design answer.
"""
from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass

import click
from qdrant_client import QdrantClient
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt

from sage.config import settings
from sage.interview import journal as J
from sage.llm import LLMProvider, get_llm_provider
from sage.obs import metrics
from sage.obs.otel import span
from sage.rag.retriever import RetrievedChunk, retrieve

console = Console()

GENERATE_PROMPT = """You generate ONE interview question for which the source material below is the answer. The question should be answerable using ONLY the source material — do not invent details. Aim for an open-ended technical question (avoid yes/no). Return ONLY the question text, no preamble.

SOURCE MATERIAL:
{chunk_text}

QUESTION:"""

GRADE_PROMPT_FLASH = """You are grading a candidate's interview answer strictly against the provided source material. Only credit information present in the source.

QUESTION: {question}

SOURCE MATERIAL (ground truth):
{chunk_text}

CANDIDATE ANSWER:
{user_answer}

Return strict JSON with these keys and nothing else:
{{
  "score": <number 0.0-1.0>,
  "feedback": "<2-3 sentences: what was good, what was missing>",
  "model_answer": "<a tight 4-8 sentence strong-candidate answer drawn from the source>"
}}"""

PROBE_PROMPT = """The candidate answered partially. Ask ONE focused follow-up question that probes the most important missing point — based ONLY on the source material below. Return only the follow-up question.

ORIGINAL QUESTION: {question}
SOURCE MATERIAL:
{chunk_text}
CANDIDATE ANSWER: {user_answer}

FOLLOW-UP:"""


@dataclass
class GradeResult:
    score: float
    feedback: str
    model_answer: str


def _parse_grade(raw: str) -> GradeResult:
    """Robust parse: try JSON, fall back to score regex + best-effort split."""
    try:
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if json_match:
            obj = json.loads(json_match.group(0))
            return GradeResult(
                score=max(0.0, min(1.0, float(obj.get("score", 0.0)))),
                feedback=str(obj.get("feedback", "")).strip(),
                model_answer=str(obj.get("model_answer", "")).strip(),
            )
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    score_match = re.search(r"(?:score|grade)[:\s=]+([0-9]*\.?[0-9]+)", raw, re.IGNORECASE)
    score = float(score_match.group(1)) if score_match else 0.0
    return GradeResult(
        score=max(0.0, min(1.0, score)),
        feedback="(could not parse grader output cleanly)",
        model_answer=raw.strip(),
    )


def _sample_chunks(kb: str, topic: str | None, n: int) -> list[RetrievedChunk]:
    if topic:
        return retrieve(topic, kb_filter=kb, top_k=n)

    client = QdrantClient(url=str(settings.qdrant_url))
    collection = settings.collection_for[kb]
    pool, _ = client.scroll(
        collection_name=collection,
        limit=max(n * 8, 40),
        with_payload=True,
        with_vectors=False,
    )
    if not pool:
        return []
    random.shuffle(pool)
    out: list[RetrievedChunk] = []
    for p in pool[:n]:
        payload = p.payload or {}
        out.append(
            RetrievedChunk(
                score=1.0,
                kb=payload.get("kb", kb),
                rel_path=payload.get("rel_path", payload.get("path", "")),
                title=payload.get("title", ""),
                heading=payload.get("heading", ""),
                text=payload.get("text", ""),
                vector=None,  # type: ignore[arg-type]
            )
        )
    return out


def _read_answer(mode: str) -> str:
    """flash/socratic: single line. mock: $EDITOR."""
    if mode == "mock":
        text = click.edit(
            "# Type your answer below. Save and close to submit. Lines starting with # are stripped.\n\n",
            extension=".md",
            require_save=False,
        )
        if text is None:
            return ""
        return "\n".join(
            line for line in text.splitlines() if not line.strip().startswith("#")
        ).strip()
    return Prompt.ask("[bold cyan]your answer[/bold cyan] (or 'skip')").strip()


def run(kb: str, topic: str | None, n: int, mode: str) -> None:
    if kb not in settings.kb_paths:
        raise ValueError(f"Unknown KB '{kb}'. Options: {list(settings.kb_paths)}")
    if mode not in {"flash", "socratic", "mock"}:
        raise ValueError(f"Unknown mode '{mode}'. Options: flash, socratic, mock")

    with span("interview.quiz", kb=kb, topic=topic or "", n=n, mode=mode):
        chunks = _sample_chunks(kb, topic, n)
        if not chunks:
            console.print(f"[yellow]No chunks found for kb={kb} topic={topic!r}.[/yellow]")
            return

        provider: LLMProvider = get_llm_provider("ollama")
        scores: list[float] = []

        for i, chunk in enumerate(chunks, start=1):
            console.rule(f"[bold]{i}/{len(chunks)}[/bold]  {chunk.kb}/{chunk.rel_path}")

            with span("interview.generate_question", chunk=chunk.rel_path):
                question = provider.generate(
                    [{"role": "user", "content": GENERATE_PROMPT.format(chunk_text=chunk.text)}]
                ).strip()

            console.print(Panel(question, title="question", border_style="cyan"))
            user_answer = _read_answer(mode)
            if user_answer.lower() in {"skip", ""}:
                console.print("[dim]skipped[/dim]")
                continue

            with span("interview.grade", chunk=chunk.rel_path):
                grade_raw = provider.generate(
                    [
                        {
                            "role": "user",
                            "content": GRADE_PROMPT_FLASH.format(
                                question=question,
                                chunk_text=chunk.text,
                                user_answer=user_answer,
                            ),
                        }
                    ]
                )
            grade = _parse_grade(grade_raw)

            score_color = "green" if grade.score >= 0.7 else "yellow" if grade.score >= 0.4 else "red"
            console.print(
                Panel(
                    Markdown(
                        f"**score:** [{score_color}]{grade.score:.2f}[/{score_color}]\n\n"
                        f"**feedback:** {grade.feedback}\n\n"
                        f"**model answer:**\n\n{grade.model_answer}\n\n"
                        f"_source: {chunk.rel_path}_"
                    ),
                    title="grade",
                    border_style=score_color,
                )
            )
            scores.append(grade.score)
            metrics.quiz_score().record(
                grade.score, {"kb": kb, "topic": topic or "(none)", "mode": mode}
            )

            J.append(
                J.JournalEntry(
                    timestamp=J.now_iso(),
                    mode=f"quiz-{mode}",
                    kb=kb,
                    topic=topic,
                    question=question,
                    your_answer=user_answer,
                    kb_answer=grade.model_answer,
                    score=grade.score,
                    sources=[chunk.rel_path],
                )
            )

            if mode == "socratic" and grade.score < 0.7:
                with span("interview.probe"):
                    follow_up = provider.generate(
                        [
                            {
                                "role": "user",
                                "content": PROBE_PROMPT.format(
                                    question=question,
                                    chunk_text=chunk.text,
                                    user_answer=user_answer,
                                ),
                            }
                        ]
                    ).strip()
                console.print(Panel(follow_up, title="follow-up", border_style="magenta"))
                fu_answer = Prompt.ask("[bold cyan]your answer[/bold cyan] (or 'skip')").strip()
                if fu_answer and fu_answer.lower() != "skip":
                    J.append(
                        J.JournalEntry(
                            timestamp=J.now_iso(),
                            mode=f"quiz-{mode}-probe",
                            kb=kb,
                            topic=topic,
                            question=follow_up,
                            your_answer=fu_answer,
                            kb_answer=chunk.text,
                            score=None,
                            sources=[chunk.rel_path],
                            notes="probe-followup",
                        )
                    )

        if scores:
            mean = sum(scores) / len(scores)
            console.rule()
            console.print(
                f"[bold]session:[/bold] {len(scores)} graded, mean = "
                f"[{'green' if mean >= 0.7 else 'yellow' if mean >= 0.4 else 'red'}]{mean:.2f}[/]"
            )
