from __future__ import annotations

from dataclasses import dataclass

import httpx
from rich.console import Console
from rich.table import Table

from sage.config import settings

console = Console()


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def check_ollama() -> Check:
    try:
        url = f"{str(settings.ollama_base_url).rstrip('/')}/api/tags"
        r = httpx.get(url, timeout=2.0)
        r.raise_for_status()
        models = [m["name"] for m in r.json().get("models", [])]
        if settings.ollama_model in models:
            return Check("ollama", True, f"reachable; {settings.ollama_model} pulled")
        return Check(
            "ollama",
            False,
            f"reachable but {settings.ollama_model} missing; "
            f"run: ollama pull {settings.ollama_model}",
        )
    except httpx.HTTPError as e:
        return Check("ollama", False, f"unreachable: {e!s}")


def check_qdrant() -> Check:
    try:
        url = f"{str(settings.qdrant_url).rstrip('/')}/readyz"
        r = httpx.get(url, timeout=2.0)
        r.raise_for_status()
        return Check("qdrant", True, "ready")
    except httpx.HTTPError as e:
        return Check("qdrant", False, f"unreachable: {e!s}")


def check_otel_collector() -> Check:
    """Best-effort: hit the otel-collector's Prometheus exposition port (8889).
    The OTLP gRPC port (4317) doesn't speak HTTP so we can't probe it here."""
    try:
        r = httpx.get("http://127.0.0.1:8889/metrics", timeout=2.0)
        r.raise_for_status()
        return Check("otel-collector", True, "Prometheus exposition reachable on :8889")
    except httpx.HTTPError as e:
        return Check(
            "otel-collector",
            False,
            f"unreachable on :8889 (telemetry will fail open): {e!s}",
        )


def check_grafana() -> Check:
    try:
        r = httpx.get("http://127.0.0.1:3000/api/health", timeout=2.0)
        r.raise_for_status()
        return Check("grafana", True, "ready — open http://127.0.0.1:3000")
    except httpx.HTTPError as e:
        return Check("grafana", False, f"unreachable: {e!s}")


def check_kb_paths() -> Check:
    missing = [name for name, path in settings.kb_paths.items() if not path.exists()]
    if missing:
        return Check("kb_paths", False, f"missing: {', '.join(missing)}")
    return Check("kb_paths", True, "all 3 KB roots present")


def check_embedder() -> Check:
    try:
        from sentence_transformers import SentenceTransformer  # noqa: F401
        return Check("embedder", True, f"sentence-transformers importable; model={settings.embedding_model}")
    except ImportError as e:
        return Check("embedder", False, f"sentence-transformers not installed: {e!s}")


def run() -> int:
    checks = [
        check_ollama(),
        check_qdrant(),
        check_otel_collector(),
        check_grafana(),
        check_kb_paths(),
        check_embedder(),
    ]

    table = Table(title="sage doctor")
    table.add_column("check")
    table.add_column("status")
    table.add_column("detail")

    for c in checks:
        status = "[green]OK[/green]" if c.ok else "[red]FAIL[/red]"
        table.add_row(c.name, status, c.detail)

    console.print(table)
    return 0 if all(c.ok for c in checks) else 1
