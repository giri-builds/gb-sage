from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from pypdf import PdfReader

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)", re.DOTALL)


@dataclass
class Document:
    path: Path
    kb: str
    title: str
    text: str
    frontmatter: dict[str, str]


def parse_frontmatter(content: str) -> tuple[dict[str, str], str]:
    match = FRONTMATTER_RE.match(content)
    if not match:
        return {}, content
    fm: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fm[key.strip()] = value.strip().strip("\"'")
    return fm, match.group(2)


def _read_md(path: Path) -> tuple[dict[str, str], str]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    return parse_frontmatter(raw)


def _read_pdf(path: Path) -> tuple[dict[str, str], str]:
    try:
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return {}, "\n\n".join(pages)
    except Exception as e:
        return {}, f"<PDF read error: {e}>"


def _title_for(path: Path, fm: dict[str, str], text: str) -> str:
    if fm.get("title"):
        return fm["title"]
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s.lstrip("# ").strip()
    return path.stem.replace("-", " ").replace("_", " ").title()


def iter_documents(kb: str, root: Path) -> Iterator[Document]:
    if not root.exists():
        return
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if "/.git/" in str(path) or path.name.startswith("."):
            continue
        suffix = path.suffix.lower()
        if suffix == ".md":
            fm, text = _read_md(path)
        elif suffix == ".pdf":
            fm, text = _read_pdf(path)
        else:
            continue
        if not text.strip():
            continue
        yield Document(
            path=path,
            kb=kb,
            title=_title_for(path, fm, text),
            text=text,
            frontmatter=fm,
        )
