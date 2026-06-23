from __future__ import annotations

import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, MofNCompleteColumn

from sage.config import settings
from sage.ingest import embedder
from sage.ingest.chunker import Chunk, chunk_document
from sage.ingest.loader import iter_documents
from sage.obs.otel import span

console = Console()

# Stable namespace for deriving deterministic point IDs from (kb, path, chunk_index).
_POINT_NAMESPACE = uuid.UUID("0a5e0000-1234-5678-9abc-000000000001")


def _client() -> QdrantClient:
    return QdrantClient(url=str(settings.qdrant_url))


def _ensure_collection(client: QdrantClient, name: str, rebuild: bool) -> None:
    exists = client.collection_exists(name)
    if exists and rebuild:
        client.delete_collection(name)
        exists = False
    if not exists:
        client.create_collection(
            collection_name=name,
            vectors_config=qm.VectorParams(
                size=settings.embedding_dim, distance=qm.Distance.COSINE
            ),
        )


def _point_id(chunk: Chunk) -> str:
    key = f"{chunk.kb}::{chunk.path}::{chunk.chunk_index}"
    return str(uuid.uuid5(_POINT_NAMESPACE, key))


def _existing_sha256(client: QdrantClient, collection: str, point_id: str) -> str | None:
    try:
        points = client.retrieve(
            collection_name=collection,
            ids=[point_id],
            with_payload=["content_sha256"],
            with_vectors=False,
        )
    except Exception:
        return None
    if not points:
        return None
    return points[0].payload.get("content_sha256") if points[0].payload else None


def _upsert_batch(client: QdrantClient, collection: str, chunks: list[Chunk]) -> int:
    if not chunks:
        return 0
    with span("ingest.qdrant_upsert", collection=collection, count=len(chunks)):
        vectors = embedder.embed([c.text for c in chunks])
        points = [
            qm.PointStruct(
                id=_point_id(c),
                vector=vectors[i].tolist(),
                payload={
                    "kb": c.kb,
                    "path": str(c.path),
                    "rel_path": _rel_path(c.path, c.kb),
                    "title": c.title,
                    "heading": c.heading,
                    "chunk_index": c.chunk_index,
                    "text": c.text,
                    "content_sha256": c.content_sha256,
                },
            )
            for i, c in enumerate(chunks)
        ]
        client.upsert(collection_name=collection, points=points, wait=True)
        return len(points)


def _rel_path(path: Path, kb: str) -> str:
    root = settings.kb_paths[kb]
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def ingest(kb_filter: str | None = None, rebuild: bool = False, batch_size: int = 64) -> None:
    with span("cli.ingest", kb=kb_filter or "all", rebuild=rebuild):
        client = _client()
        target_kbs = [kb_filter] if kb_filter else list(settings.kb_paths.keys())
        if kb_filter and kb_filter not in settings.kb_paths:
            raise ValueError(f"Unknown KB '{kb_filter}'. Options: {list(settings.kb_paths.keys())}")

        summary: dict[str, dict[str, int]] = {}

        for kb in target_kbs:
            collection = settings.collection_for[kb]
            _ensure_collection(client, collection, rebuild)

            with span("ingest.load_kb", kb=kb):
                docs = list(iter_documents(kb, settings.kb_paths[kb]))
                all_chunks: list[Chunk] = []
                for doc in docs:
                    all_chunks.extend(chunk_document(doc))

            skipped = 0
            upserted = 0
            with Progress(
                SpinnerColumn(),
                TextColumn(f"[cyan]{kb}[/cyan]"),
                BarColumn(),
                MofNCompleteColumn(),
                TextColumn("{task.description}"),
                console=console,
            ) as progress:
                task = progress.add_task("indexing", total=len(all_chunks))
                pending: list[Chunk] = []
                for chunk in all_chunks:
                    if not rebuild:
                        existing = _existing_sha256(client, collection, _point_id(chunk))
                        if existing == chunk.content_sha256:
                            skipped += 1
                            progress.advance(task)
                            continue
                    pending.append(chunk)
                    if len(pending) >= batch_size:
                        upserted += _upsert_batch(client, collection, pending)
                        progress.advance(task, advance=len(pending))
                        pending = []
                if pending:
                    upserted += _upsert_batch(client, collection, pending)
                    progress.advance(task, advance=len(pending))

            summary[kb] = {
                "docs": len(docs),
                "chunks": len(all_chunks),
                "upserted": upserted,
                "skipped": skipped,
            }

        console.print()
        for kb, s in summary.items():
            console.print(
                f"[bold green]{kb}[/bold green] → {s['docs']} docs, "
                f"{s['chunks']} chunks ({s['upserted']} upserted, {s['skipped']} unchanged)"
            )
