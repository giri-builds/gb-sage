from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from sage.config import settings
from sage.ingest import embedder
from sage.obs import metrics
from sage.obs.otel import span

DEFAULT_TOP_K = 5
SCORE_FLOOR = 0.55
MMR_LAMBDA = 0.7
RETRIEVE_POOL = 20  # over-fetch then MMR rerank to top_k


@dataclass
class RetrievedChunk:
    score: float
    kb: str
    rel_path: str
    title: str
    heading: str
    text: str
    vector: np.ndarray


def _client() -> QdrantClient:
    return QdrantClient(url=str(settings.qdrant_url))


def _search_one(client: QdrantClient, collection: str, qvec: np.ndarray, pool: int) -> list[RetrievedChunk]:
    res = client.query_points(
        collection_name=collection,
        query=qvec.tolist(),
        limit=pool,
        with_payload=True,
        with_vectors=True,
        score_threshold=SCORE_FLOOR,
    ).points
    out: list[RetrievedChunk] = []
    for p in res:
        payload = p.payload or {}
        vec = np.asarray(p.vector, dtype=np.float32) if p.vector is not None else qvec
        out.append(
            RetrievedChunk(
                score=float(p.score),
                kb=payload.get("kb", ""),
                rel_path=payload.get("rel_path", payload.get("path", "")),
                title=payload.get("title", ""),
                heading=payload.get("heading", ""),
                text=payload.get("text", ""),
                vector=vec,
            )
        )
    return out


def _mmr(qvec: np.ndarray, candidates: list[RetrievedChunk], top_k: int, lam: float) -> list[RetrievedChunk]:
    if len(candidates) <= top_k:
        return candidates
    selected: list[RetrievedChunk] = []
    remaining = list(candidates)
    q = qvec / (np.linalg.norm(qvec) + 1e-9)
    while remaining and len(selected) < top_k:
        scores = []
        for c in remaining:
            cv = c.vector / (np.linalg.norm(c.vector) + 1e-9)
            relevance = float(q @ cv)
            if not selected:
                diversity_penalty = 0.0
            else:
                sims = []
                for s in selected:
                    sv = s.vector / (np.linalg.norm(s.vector) + 1e-9)
                    sims.append(float(cv @ sv))
                diversity_penalty = max(sims)
            scores.append(lam * relevance - (1 - lam) * diversity_penalty)
        best = int(np.argmax(scores))
        selected.append(remaining.pop(best))
    return selected


def retrieve(
    question: str,
    kb_filter: str | None = None,
    top_k: int = DEFAULT_TOP_K,
) -> list[RetrievedChunk]:
    with span("rag.retrieve", kb=kb_filter or "all", top_k=top_k):
        client = _client()
        qvec = embedder.embed([question])[0]

        collections: list[str]
        if kb_filter:
            if kb_filter not in settings.collection_for:
                raise ValueError(f"Unknown KB '{kb_filter}'")
            collections = [settings.collection_for[kb_filter]]
        else:
            collections = list(settings.collection_for.values())

        pool: list[RetrievedChunk] = []
        for col in collections:
            try:
                pool.extend(_search_one(client, col, qvec, RETRIEVE_POOL))
            except Exception:
                continue
        pool.sort(key=lambda c: c.score, reverse=True)
        pool = pool[: RETRIEVE_POOL * (1 if kb_filter else len(collections))]
        if pool:
            metrics.retrieve_top_score().record(
                pool[0].score, {"kb": kb_filter or "all"}
            )
        return _mmr(qvec, pool, top_k=top_k, lam=MMR_LAMBDA)
