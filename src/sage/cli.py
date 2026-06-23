from __future__ import annotations

import sys
from typing import Optional

import typer

from sage import _doctor
from sage.obs import otel

app = typer.Typer(
    name="sage",
    help="gb-sage — local RAG chatbot + newsletter agent over personal engineering KBs.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def _main() -> None:
    """Initialize observability for every command invocation."""
    otel.init()
    try:
        from sage.obs.metrics import register_qdrant_size_callback

        register_qdrant_size_callback()
    except Exception:
        pass


@app.command()
def doctor() -> None:
    """Check that Ollama, Qdrant, KB paths, and embedder are reachable/usable."""
    sys.exit(_doctor.run())


@app.command()
def ingest(
    kb: Optional[str] = typer.Option(None, help="Restrict to one KB: ai|platform|data"),
    rebuild: bool = typer.Option(False, help="Drop and rebuild collections"),
) -> None:
    """Index the three knowledge bases into Qdrant."""
    from sage.ingest.indexer import ingest as run_ingest

    run_ingest(kb_filter=kb, rebuild=rebuild)


@app.command()
def chat(
    question: str = typer.Argument(..., help="Question to ask the KBs."),
    kb: Optional[str] = typer.Option(None, help="Restrict to one KB: ai|platform|data"),
    top_k: int = typer.Option(5, help="Number of context chunks to retrieve"),
) -> None:
    """Ask a question against the indexed KBs."""
    from rich.console import Console
    from rich.markdown import Markdown
    from rich.panel import Panel

    from sage.rag.chat import RateLimitExceeded, ask

    console = Console()
    try:
        result = ask(question, kb_filter=kb, top_k=top_k)
    except RateLimitExceeded as e:
        console.print(
            Panel(
                f"Rate limit exceeded. Retry in ~{e.retry_after:.1f}s.",
                title="rate-limited",
                border_style="yellow",
            )
        )
        raise typer.Exit(code=2)

    if result.blocked_reason:
        console.print(
            Panel(
                result.answer,
                title=f"refused — {result.blocked_reason}",
                border_style="yellow",
            )
        )
        return

    console.print(Panel(Markdown(result.answer), title="answer", border_style="green"))
    if result.warnings:
        console.print(f"\n[yellow]warnings:[/yellow] {', '.join(result.warnings)}")
    if result.sources:
        console.print("\n[bold]sources[/bold]")
        for s in result.sources:
            heading = f" — {s.heading}" if s.heading else ""
            console.print(
                f"  [cyan]{s.kb}[/cyan]/{s.rel_path}{heading}  "
                f"[dim]score={s.score:.3f}[/dim]"
            )


@app.command()
def quiz(
    kb: str = typer.Option("ai", help="Which KB: ai|platform|data"),
    topic: Optional[str] = typer.Option(None, help="Optional topic filter (e.g. rag, kafka)"),
    n: int = typer.Option(5, help="Number of questions"),
    mode: str = typer.Option("socratic", help="flash|socratic|mock"),
) -> None:
    """Drill yourself with KB-grounded questions."""
    from sage.interview.quiz import run

    run(kb=kb, topic=topic, n=n, mode=mode)


@app.command()
def verify(
    question: str = typer.Argument(..., help="Question encountered in/after an interview."),
    my_answer: Optional[str] = typer.Option(None, "--my-answer", help="Your answer (for journaling)"),
    kb: Optional[str] = typer.Option(None, help="Restrict to one KB: ai|platform|data"),
) -> None:
    """Cross-verify an interview question against the KBs."""
    from sage.interview.verify import render, run
    from sage.rag.chat import RateLimitExceeded

    try:
        result = run(question=question, my_answer=my_answer, kb_filter=kb)
    except RateLimitExceeded as e:
        typer.echo(f"Rate limit exceeded; retry in ~{e.retry_after:.1f}s.")
        raise typer.Exit(code=2)
    render(result)


journal_app = typer.Typer(help="Inspect the quiz/verify journal.")
app.add_typer(journal_app, name="journal")


@journal_app.command("review")
def journal_review(
    since: str = typer.Option("30d", help="Review window, e.g. 30d, 7d, 24h"),
) -> None:
    """Surface weak topics and recent verifies into a markdown report under pending/."""
    from rich.console import Console

    from sage.interview.journal import review

    path = review(since=since)
    Console().print(f"[green]wrote[/green] {path}")


agent_app = typer.Typer(help="Daily newsletter ingestion agent.")
app.add_typer(agent_app, name="agent")


@agent_app.command("auth")
def agent_auth() -> None:
    """Run Gmail OAuth flow and cache token at secrets/token.json."""
    from rich.console import Console

    from sage.agent.gmail_client import authenticate
    from sage.config import settings

    console = Console()
    creds = authenticate(settings.gmail_credentials_path, settings.gmail_token_path)
    console.print(f"[green]token saved[/green] {settings.gmail_token_path} (valid={creds.valid})")


@agent_app.command("run")
def agent_run(
    since: str = typer.Option("1d", help="How far back to scan, e.g. 1d, 6h"),
    max_messages: int = typer.Option(50, "--max", help="Max messages to process"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Skip writes; log decisions only"),
) -> None:
    """Fetch newsletters, classify, dedup, and write to pending/."""
    from sage.agent.pipeline import run as run_agent

    run_agent(since=since, max_messages=max_messages, dry_run=dry_run)


if __name__ == "__main__":
    app()
