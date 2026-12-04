"""Read .docx (straight from the OOXML zip, numbering included), text-layer .pdf, .txt and .md."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass
class Block:
    """One paragraph. label is the list number ('3.2', '(a)') when the source carried one."""

    text: str
    label: str = ""
    heading: bool = False


def read_blocks(path: str | Path) -> list[Block]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".docx":
        return docx_blocks(p)
    if ext == ".pdf":
        return text_blocks(pdf_text(p))
    if ext in (".md", ".markdown"):
        return text_blocks(p.read_text(encoding="utf-8-sig"), markdown=True)
    if ext in (".txt", ".text", ""):
        return text_blocks(p.read_text(encoding="utf-8-sig"))
    raise ValueError(f"unsupported file type: {ext or p.name} (use .docx, .pdf, .txt or .md)")


# ---- plain text and markdown --------------------------------------------------------------------

LABEL_LINE = re.compile(r"^\s*(?:(?:section|article|clause)\s+)?(\d+(?:\.\d+)*\.?|\([a-z0-9]{1,4}\))\s+(?=\S)", re.I)


def _is_heading(buf: list[str]) -> bool:
    return len(buf) == 1 and len(buf[0].split()) <= 8 and buf[0].strip().isupper()


def text_blocks(text: str, markdown: bool = False) -> list[Block]:
    """Paragraphs split on blank lines; a line that starts with a clause number also starts one."""
    blocks: list[Block] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            joined = ""
            for s in (x.strip() for x in buf):
                # "then-" + "current" from a hard wrap at a hyphen keeps the hyphen and drops the space
                joined += s if joined.endswith("-") and joined[-2:-1].isalpha() else (" " if joined else "") + s
            blocks.append(Block(joined))
            buf.clear()

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            flush()
            continue
        if markdown and re.match(r"^\s*#{1,6}\s+", line):
            flush()
            blocks.append(Block(re.sub(r"^\s*#{1,6}\s+", "", line).strip(), heading=True))
            continue
        if markdown:
            line = re.sub(r"^\s*[-*+]\s+", "", line)
            line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
        # A hard-wrapped sentence can put "30 days" or "(30)" at the start of a line, so a number only
        # opens a new clause when the previous line finished a sentence or heading.
        if LABEL_LINE.match(line) and (not buf or buf[-1].rstrip().endswith((".", ":", ";")) or _is_heading(buf)):
            flush()
        buf.append(line)
    flush()
    return blocks


def pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - depends on the optional extra
        raise RuntimeError("PDF input needs the optional extra: pip install contract-dates[pdf]") from exc
    pages = [page.extract_text() or "" for page in PdfReader(str(path)).pages]
    text = "\n".join(pages)
    if pages and len(text.strip()) < 20:
        raise ValueError(f"{path.name}: no text layer found (scanned PDF?). OCR is not supported.")
    return text


# ---- docx ---------------------------------------------------------------------------------------

def _roman(n: int) -> str:
    vals = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"),
            (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))
    out = ""
    for v, s in vals:
        q, n = divmod(n, v)
        out += s * q
    return out


def _fmt(n: int, kind: str) -> str:
    if kind == "lowerLetter":
        return chr(96 + (n - 1) % 26 + 1)
    if kind == "upperLetter":
        return chr(64 + (n - 1) % 26 + 1)
    if kind == "lowerRoman":
        return _roman(n)
    if kind == "upperRoman":
        return _roman(n).upper()
    return str(n)


class Numbering:
    """Rebuilds list labels from numbering.xml: abstract definitions, level text like '%1.%2', counters."""

    def __init__(self, xml: bytes | None):
        self.levels: dict[str, dict[int, tuple[int, str, str]]] = {}
        self.num_to_abs: dict[str, str] = {}
        self.counters: dict[str, list[int]] = {}
        if not xml:
            return
        root = ET.fromstring(xml)
        for absn in root.iter(f"{W}abstractNum"):
            lv = {}
            for lvl in absn.iter(f"{W}lvl"):
                def val(tag: str, default: str, lvl=lvl) -> str:
                    el = lvl.find(f"{W}{tag}")
                    return el.get(f"{W}val", default) if el is not None else default
                ilvl = int(lvl.get(f"{W}ilvl", "0"))
                lv[ilvl] = (int(val("start", "1")), val("numFmt", "decimal"), val("lvlText", f"%{ilvl + 1}."))
            self.levels[absn.get(f"{W}abstractNumId", "")] = lv
        for num in root.iter(f"{W}num"):
            ref = num.find(f"{W}abstractNumId")
            if ref is not None:
                self.num_to_abs[num.get(f"{W}numId", "")] = ref.get(f"{W}val", "")

    def label(self, num_id: str, ilvl: int) -> str:
        abs_id = self.num_to_abs.get(num_id)
        lv = self.levels.get(abs_id or "", {})
        if ilvl not in lv or lv[ilvl][1] in ("bullet", "none"):
            return ""
        counts = self.counters.setdefault(abs_id or num_id, [0] * 9)
        counts[ilvl] = counts[ilvl] + 1 if counts[ilvl] else lv[ilvl][0]
        for deeper in range(ilvl + 1, 9):
            counts[deeper] = 0
        text = lv[ilvl][2]
        for k in range(ilvl + 1):
            start, fmt, _ = lv.get(k, (1, "decimal", ""))
            text = text.replace(f"%{k + 1}", _fmt(counts[k] or start, fmt))
        return text.strip()


def _paragraph_text(p: ET.Element) -> str:
    parts = []
    for el in p.iter():
        if el.tag == f"{W}t" and el.text:
            parts.append(el.text)
        elif el.tag in (f"{W}tab", f"{W}br"):
            parts.append(" ")
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def docx_blocks(path: Path) -> list[Block]:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        root = ET.fromstring(z.read("word/document.xml"))
        numbering = Numbering(z.read("word/numbering.xml") if "word/numbering.xml" in names else None)
    blocks: list[Block] = []
    for p in root.iter(f"{W}p"):
        text = _paragraph_text(p)
        if not text:
            continue
        label, heading = "", False
        ppr = p.find(f"{W}pPr")
        if ppr is not None:
            style = ppr.find(f"{W}pStyle")
            sid = style.get(f"{W}val", "") if style is not None else ""
            heading = bool(re.fullmatch(r"(?i)heading\d|title", sid))
            numpr = ppr.find(f"{W}numPr")
            if numpr is not None:
                ilvl_el, num_el = numpr.find(f"{W}ilvl"), numpr.find(f"{W}numId")
                ilvl = int(ilvl_el.get(f"{W}val", "0")) if ilvl_el is not None else 0
                num_id = num_el.get(f"{W}val", "0") if num_el is not None else "0"
                if num_id != "0":
                    label = numbering.label(num_id, ilvl)
        blocks.append(Block(text, label, heading))
    return blocks
