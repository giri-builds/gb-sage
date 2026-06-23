"""Qdrant-similarity-based dedup for incoming newsletter content.

Verdict thresholds (cosine similarity, normalized embeddings):
  >= 0.92 → near-duplicate  → DROP
  >= 0.78 → merge candidate → write under pending/<date>/<kb>/_merge/
  <  0.78 → novel           → write under pending/<date>/<kb>/
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from qdrant_client import QdrantClient

from sage.config import settings
from sage.ingest import embedder
from sage.obs.otel import span

DROP_THRESHOLD = 0.92
MERGE_THRESHOLD = 0.78


@dataclass
class DedupResult:
    verdict: str             # "duplicate" | "merge" | "new"
    max_score: float
    similar: list[tuple[str, float]] = field(default_factory=list)  # (rel_path, score)


def _classify_score(max_score: float) -> str:
    if max_score >= DROP_THRESHOLD:
        return "duplicate"
    if max_score >= MERGE_THRESHOLD:
        return "merge"
    return "new"


def dedup(
    content: str,
    kb: str,
    top_k: int = 3,
    embed_fn: Callable[[list[str]], np.ndarray] | None = None,
    qdrant: QdrantClient | None = None,
) -> DedupResult:
    if kb not in settings.collection_for:
        raise ValueError(f"Unknown KB '{kb}'")
    with span("agent.dedup", kb=kb):
        embed_fn = embed_fn or embedder.embed
        qdrant = qdrant or QdrantClient(url=str(settings.qdrant_url))
        collection = settings.collection_for[kb]
        try:
            vec = embed_fn([content])[0]
        except Exception:
            return DedupResult(verdict="new", max_score=0.0, similar=[])
        try:
            res = qdrant.query_points(
                collection_name=collection,
                query=vec.tolist() if hasattr(vec, "tolist") else list(vec),
                limit=top_k,
                with_payload=True,
            ).points
        except Exception:
            return DedupResult(verdict="new", max_score=0.0, similar=[])
        if not res:
            return DedupResult(verdict="new", max_score=0.0, similar=[])
        similar = [
            ((p.payload or {}).get("rel_path", ""), float(p.score))
            for p in res
        ]
        max_score = similar[0][1]
        return DedupResult(
            verdict=_classify_score(max_score),
            max_score=max_score,
            similar=similar,
        )
