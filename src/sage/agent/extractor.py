"""HTML newsletter → clean markdown.

We use BeautifulSoup + markdownify rather than trafilatura because newsletters
are typically email HTML (table-heavy, tracking-pixel-laden) where trafilatura's
web-article heuristics underperform.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup
from markdownify import markdownify as md_convert

UTM_PARAM_RE = re.compile(r"[?&](utm_[^=]+|mc_[a-z]+|fbclid|gclid|ref|source)=[^&\s]+")
TRAILING_QSEP_RE = re.compile(r"\?(?=$|\s|\))")
FOOTER_PATTERNS = [
    re.compile(r"\n+You're receiving this email because.*$", re.IGNORECASE | re.DOTALL),
    re.compile(r"\n+Unsubscribe[^\n]*?(\n|$).*$", re.IGNORECASE | re.DOTALL),
    re.compile(r"\n+View (this )?email in (your )?browser.*$", re.IGNORECASE | re.DOTALL),
    re.compile(r"\n+Manage (your )?(email )?preferences.*$", re.IGNORECASE | re.DOTALL),
    re.compile(r"\n+© ?\d{4}.*$", re.IGNORECASE | re.DOTALL),
]


@dataclass
class ExtractedContent:
    title: str
    markdown: str
    char_count: int


def _strip_tracking_pixels(soup: BeautifulSoup) -> None:
    for img in soup.find_all("img"):
        attrs = img.attrs or {}
        w = str(attrs.get("width", "")).strip()
        h = str(attrs.get("height", "")).strip()
        src = str(attrs.get("src", "")).lower()
        if w in {"1", "0"} or h in {"1", "0"}:
            img.decompose()
            continue
        if any(t in src for t in ("/track/", "tracking", "/open?", "pixel.gif", "beacon")):
            img.decompose()


def _pick_title(soup: BeautifulSoup) -> str:
    for tag_name in ("h1", "h2", "title"):
        first = soup.find(tag_name)
        if first:
            text = first.get_text(" ", strip=True)
            if text and len(text) >= 3:
                return text[:200]
    return "(untitled newsletter)"


def _strip_query_params(md: str) -> str:
    md = UTM_PARAM_RE.sub("", md)
    md = TRAILING_QSEP_RE.sub("", md)
    return md


def _strip_footers(md: str) -> str:
    for pat in FOOTER_PATTERNS:
        md = pat.sub("", md)
    return md


def extract(html: str, fallback_text: str = "") -> ExtractedContent:
    if not html or not html.strip():
        text = (fallback_text or "").strip()
        return ExtractedContent(title="(untitled newsletter)", markdown=text, char_count=len(text))

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head", "meta", "link", "noscript"]):
        tag.decompose()
    _strip_tracking_pixels(soup)

    title = _pick_title(soup)

    markdown = md_convert(str(soup), heading_style="ATX")
    markdown = _strip_query_params(markdown)
    markdown = _strip_footers(markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()

    return ExtractedContent(title=title, markdown=markdown, char_count=len(markdown))
