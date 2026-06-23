from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from sage.ingest.loader import Document

CHUNK_SIZE = 800
OVERLAP = 80
MIN_CHUNK = 64


@dataclass
class Chunk:
    kb: str
    path: Path
    title: str
    heading: str
    chunk_index: int
    text: str

    @property
    def content_sha256(self) -> str:
        h = hashlib.sha256()
        h.update(self.text.encode("utf-8", errors="replace"))
        return h.hexdigest()


def _split_with_overlap(text: str) -> list[str]:
    text = text.strip()
    if len(text) <= CHUNK_SIZE:
        return [text] if text else []
    out: list[str] = []
    i = 0
    while i < len(text):
        j = min(i + CHUNK_SIZE, len(text))
        if j < len(text):
            window = text[i:j]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("\n"))
            if cut > CHUNK_SIZE // 2:
                j = i + cut + 1
        chunk = text[i:j].strip()
        if len(chunk) >= MIN_CHUNK:
            out.append(chunk)
        if j >= len(text):
            break
        i = max(j - OVERLAP, i + 1)
    return out


def chunk_document(doc: Document) -> list[Chunk]:
    """Heading-aware chunker. Splits on top-level headings, then by size with overlap."""
    sections: list[tuple[str, str]] = []
    current_heading = ""
    current_buf: list[str] = []
    for line in doc.text.splitlines():
        if line.lstrip().startswith("#"):
            if current_buf:
                sections.append((current_heading, "\n".join(current_buf).strip()))
                current_buf = []
            current_heading = line.lstrip("# ").strip()
        else:
            current_buf.append(line)
    if current_buf:
        sections.append((current_heading, "\n".join(current_buf).strip()))

    chunks: list[Chunk] = []
    idx = 0
    for heading, body in sections:
        if not body:
            continue
        for piece in _split_with_overlap(body):
            chunks.append(
                Chunk(
                    kb=doc.kb,
                    path=doc.path,
                    title=doc.title,
                    heading=heading,
                    chunk_index=idx,
                    text=piece,
                )
            )
            idx += 1
    if not chunks and doc.text.strip():
        for piece in _split_with_overlap(doc.text):
            chunks.append(
                Chunk(
                    kb=doc.kb,
                    path=doc.path,
                    title=doc.title,
                    heading="",
                    chunk_index=idx,
                    text=piece,
                )
            )
            idx += 1
    return chunks
