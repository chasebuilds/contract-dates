"""Split paragraphs into clauses (label, heading, text) and clauses into sentences."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .readers import Block

_LEAD_LABEL = re.compile(
    r"^\s*(?:(?:section|article|clause)\s+)?(?P<label>\d+(?:\.\d+)*\.?|\([a-z0-9]{1,4}\))\s+", re.I)
_INLINE_HEADING = re.compile(r"^(?P<h>[A-Z][A-Za-z'’/&,\- ]{1,48}?)\.\s+(?=[A-Z\"“(])")
_ABBREV = re.compile(
    r"(?:\b(?:Inc|Co|Corp|Ltd|No|Nos|Mr|Ms|Mrs|Dr|St|Jr|Sr|vs|U\.S|e\.g|i\.e|etc|Sec|approx"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)|\b[A-Z])\.$")


@dataclass
class Clause:
    id: str
    label: str
    heading: str
    text: str

    def title(self) -> str:
        return " ".join(x for x in (self.label, self.heading) if x) or self.id


def _looks_like_heading(text: str) -> bool:
    words = text.split()
    return (len(words) <= 8 and not text.rstrip().endswith((".", ";", ":", ","))
            and (text.isupper() or all(w[:1].isupper() or not w[:1].isalpha() for w in words)))


def segment(blocks: list[Block]) -> list[Clause]:
    """Every body paragraph becomes a clause. A heading paragraph names the clause after it."""
    clauses: list[Clause] = []
    pending_heading = ""
    for b in blocks:
        text = b.text.strip()
        if not text:
            continue
        if b.heading or (not b.label and _looks_like_heading(text)):
            pending_heading = _LEAD_LABEL.sub("", text.strip("# ").strip())
            continue
        label = b.label.rstrip(".")
        m = _LEAD_LABEL.match(text)
        if m and not label:
            label = m.group("label").rstrip(".")
            text = text[m.end():]
        heading = pending_heading
        h = _INLINE_HEADING.match(text)
        if h and len(h.group("h").split()) <= 5:
            heading = h.group("h").strip()
            text = text[h.end():]
        clauses.append(Clause(f"c{len(clauses) + 1}", label, heading, text))
        pending_heading = ""
    return clauses


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence. Avoids splitting after Inc., No., U.S. and initials."""
    spans, start = [], 0
    for m in re.finditer(r"[.!?](?=\s+[\"“(]?[A-Z0-9])", text):
        if m.group(0) == "." and _ABBREV.search(text[max(start, m.start() - 6):m.end()]):
            continue
        spans.append((start, m.end()))
        start = m.end()
        while start < len(text) and text[start].isspace():
            start += 1
    if start < len(text):
        spans.append((start, len(text)))
    return spans
