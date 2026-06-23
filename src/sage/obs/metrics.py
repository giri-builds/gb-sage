"""Lazy OTel metric instruments. Created on first access so they bind to the
SDK that `obs.otel.init()` installs (rather than the no-op default)."""
from __future__ import annotations

from functools import cache

from opentelemetry import metrics


@cache
def _meter():
    return metrics.get_meter("gb-sage")


@cache
def llm_tokens():
    return _meter().create_counter(
        "sage_llm_tokens_total",
        unit="1",
        description="Tokens consumed by LLM calls, partitioned by direction.",
    )


@cache
def llm_latency():
    return _meter().create_histogram(
        "sage_llm_latency_seconds",
        unit="s",
        description="Latency of LLM generate() calls.",
    )


@cache
def retrieve_top_score():
    return _meter().create_histogram(
        "sage_retrieve_top_score",
        unit="1",
        description="Top retrieved chunk score per query.",
    )


@cache
def guardrail_blocks():
    return _meter().create_counter(
        "sage_guardrail_blocks_total",
        unit="1",
        description="Guardrail blocks, partitioned by guardrail and reason.",
    )


@cache
def agent_messages():
    return _meter().create_counter(
        "sage_agent_messages_total",
        unit="1",
        description="Newsletter messages by outcome (new|dup|merge|dropped|secret).",
    )


@cache
def quiz_score():
    return _meter().create_histogram(
        "sage_quiz_score",
        unit="1",
        description="Self-graded quiz scores in [0,1].",
    )


@cache
def journal_entries():
    return _meter().create_counter(
        "sage_journal_entries_total",
        unit="1",
        description="Journal entries written (mode=quiz|verify).",
    )


_qdrant_gauge_registered = False


def register_qdrant_size_callback() -> None:
    """Wire `sage_qdrant_collection_size` as an observable gauge that queries
    Qdrant on each export tick.

    Idempotent. Errors during observation are swallowed — the gauge simply
    reports nothing during unreachable windows.
    """
    global _qdrant_gauge_registered
    if _qdrant_gauge_registered:
        return

    from opentelemetry.metrics import CallbackOptions, Observation
    from qdrant_client import QdrantClient

    from sage.config import settings

    def callback(_options: CallbackOptions):
        try:
            client = QdrantClient(url=str(settings.qdrant_url), timeout=2.0)
            for kb, collection in settings.collection_for.items():
                try:
                    info = client.get_collection(collection)
                    yield Observation(int(info.points_count or 0), {"kb": kb})
                except Exception:
                    continue
        except Exception:
            return

    _meter().create_observable_gauge(
        "sage_qdrant_collection_size",
        callbacks=[callback],
        unit="1",
        description="Qdrant collection point count, by KB.",
    )
    _qdrant_gauge_registered = True
