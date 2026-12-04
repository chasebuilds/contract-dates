"""Anchor dates (Effective Date, Commencement Date, Expiration Date, any defined "... Date"),
the dependency graph between them, resolution, and cycle / missing-anchor reporting."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from .clauses import Clause, sentence_spans
from .datemath import add_months, shift
from .dateparse import find_dates
from .holidays import BusinessCalendar
from .numbers import ORDINAL, QTY, Quantity, parse_ordinal, parse_quantity

NAME = r"[A-Z][\w\-]*(?:\s+[A-Z][\w\-]*){0,4}"
DEF_NAME = rf"[\"“'‘](?P<name>{NAME})[\"”'’]"
STOP = r"and|or|unless|provided|in|for|by|to|which|that|if|under|pursuant|as|with|without|at|on|whichever"
#: a reference to an anchor or event: lazy text up to punctuation or a joining word
REF = rf"(?P<ref>[^.,;:()]{{1,80}}?)(?=\s*[.,;:()]|\s+(?:{STOP})\b|\s*$)"
UNIT = r"(?P<bus>business\s+|calendar\s+|banking\s+)?(?P<unit>days?|weeks?|months?|years?)"
BEFORE_WORDS = ("before", "prior to", "preceding", "in advance of")

_DEF = re.compile(rf"(?:the\s+)?{DEF_NAME}\s+(?:means|shall mean|shall be|is|refers to)\s+", re.I)
_REL = re.compile(
    rf"^(?:the\s+(?:date|day)\s+(?:that|which)\s+is\s+|the\s+date\s+)?(?P<n>{QTY})\s+{UNIT}\s+"
    rf"(?P<dir>after|following|from|before|prior to)\s+{REF}", re.I)
_ANNIV = re.compile(rf"^the\s+(?P<ord>{ORDINAL})\s+anniversary\s+of\s+{REF}", re.I)
_ALIAS = re.compile(rf"^(?P<ref>(?:the\s+)?{NAME})(?=\s*[.,;]|\s*$)")
_AFTER_DATE = re.compile(rf"^\s*,?\s*\(\s*(?:the\s+|this\s+)?{DEF_NAME}\s*\)", re.I)
_TERM = re.compile(
    rf"\b(?:initial\s+|subscription\s+|rental\s+)?(?:term|period)\b[^.]{{0,80}}?\b(?:shall be|of|is|will be)\s+"
    rf"(?:a\s+period\s+of\s+)?(?P<n>{QTY})[\s-]+(?P<unit>years?|months?)\s+(?:commencing|beginning|starting)\s+"
    rf"(?:on\s+)?(?P<start>[^.;()]{{1,80}}?)(?=\s*[.;(,]|\s*$)", re.I)
_EXPIRE = re.compile(r"\b(?:shall|will)\s+(?:expire|end|terminate)\s+on\s+|\bending\s+on\s+", re.I)
_EXPIRY_ALIAS = re.compile(
    r"(?:expiration|expiry)(?:\s+date)?(?:\s+of\s+(?:the\s+|this\s+)?(?:initial\s+|rental\s+|subscription\s+)?"
    r"(?:term|agreement|lease|rental period|period|contract))?"
    r"|end\s+of\s+(?:the\s+|this\s+)?(?:initial\s+|rental\s+|subscription\s+)?(?:term|agreement|lease|rental period)")
_PERIOD = re.compile(r"end\s+of\s+(?:each|every)\s+(?:calendar\s+|fiscal\s+)?(month|quarter|year)")
EXPIRATION = "expiration date"


def norm_key(name: str) -> str:
    s = re.sub(r"\s+", " ", name.strip().strip("\"“”'‘’").lower())
    return re.sub(r"^(?:the|such|said)\s+", "", s)


@dataclass
class Anchor:
    key: str
    name: str
    clause_id: str
    start: int
    end: int
    text: str
    kind: str  # absolute | relative | anniversary | term | alias
    base: str | None = None
    qty: Quantity | None = None
    unit: str | None = None
    direction: int = 1
    fixed: date | None = None
    term_months: int | None = None
    date: date | None = None
    status: str = "pending"  # resolved | unresolved | cycle | conflict
    steps: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


@dataclass
class Ref:
    kind: str  # anchor | then_current | period | event | unresolved
    key: str
    text: str


@dataclass
class AnchorSet:
    anchors: dict[str, Anchor]
    consumed: dict[str, list[tuple[int, int]]]
    missing: dict[str, list[str]] = field(default_factory=dict)
    cycles: list[list[str]] = field(default_factory=list)

    def edges(self) -> list[tuple[str, str]]:
        return [(a.key, a.base) for a in self.anchors.values() if a.base]


def unit_of(bus: str | None, unit: str) -> str:
    u = unit.lower().rstrip("s")
    return "business_day" if (bus or "").strip().lower() in ("business", "banking") and u == "day" else u


def classify_ref(phrase: str, known: dict[str, Anchor] | set[str]) -> Ref:
    """Decide what a phrase after 'after' / 'prior to' points at."""
    raw = phrase.strip()
    low = norm_key(re.sub(r"^(?:the\s+)?(?:date\s+of|occurrence\s+of)\s+", "", raw.lower()))
    for key in sorted(known, key=len, reverse=True):
        if low == key or low.startswith(key + " ") or low.startswith(key + "'"):
            return Ref("anchor", key, raw)
    if "then-current" in low or "then current" in low:
        return Ref("then_current", EXPIRATION, raw)
    m = _PERIOD.match(low)
    if m:
        return Ref("period", m.group(1), raw)
    if "terminat" in low:
        return Ref("event", low, raw)
    if _EXPIRY_ALIAS.fullmatch(low):
        return Ref("anchor", EXPIRATION, raw)
    cap = re.match(rf"^(?:the\s+)?({NAME})", raw)
    if cap and re.search(r"\b(?:Date|Day)$", cap.group(1)):
        return Ref("unresolved", norm_key(cap.group(1)), raw)
    return Ref("event", low, raw)


def _consume(consumed: dict, cid: str, a: int, b: int) -> None:
    consumed.setdefault(cid, []).append((a, b))


def find_anchors(clauses: list[Clause], order: str = "US") -> AnchorSet:
    anchors: dict[str, Anchor] = {}
    consumed: dict[str, list[tuple[int, int]]] = {}
    pending_refs: list[tuple[Anchor, str]] = []

    def add(a: Anchor) -> None:
        if a.key in anchors:
            first = anchors[a.key]
            first.issues.append(f'"{a.name}" is defined again in {a.clause_id}; the first definition is used')
            return
        anchors[a.key] = a
        _consume(consumed, a.clause_id, a.start, a.end)

    for c in clauses:
        text = c.text
        for d in find_dates(text, order):
            m = _AFTER_DATE.match(text[d.end:])
            if m and re.search(r"(?:Date|Day)$", m.group("name")):
                add(Anchor(norm_key(m.group("name")), m.group("name"), c.id, d.start, d.end + m.end(),
                           text[d.start:d.end + m.end()], "absolute", fixed=d.date, issues=list(d.issues)))
        for s0, s1 in sentence_spans(text):
            sent = text[s0:s1]
            for m in _DEF.finditer(sent):
                name = m.group("name")
                if not re.search(r"(?:Date|Day)$", name):
                    continue
                rest_at = m.end()
                rest = sent[rest_at:]
                key, a = norm_key(name), None
                dm = find_dates(rest, order)
                if dm and dm[0].start == 0:
                    a = Anchor(key, name, c.id, s0 + m.start(), s0 + rest_at + dm[0].end, "", "absolute",
                               fixed=dm[0].date, issues=list(dm[0].issues))
                elif r := _REL.match(rest):
                    q = parse_quantity(r.group("n"))
                    a = Anchor(key, name, c.id, s0 + m.start(), s0 + rest_at + r.end(), "", "relative",
                               qty=q, unit=unit_of(r.group("bus"), r.group("unit")),
                               direction=-1 if r.group("dir").lower() in BEFORE_WORDS else 1)
                    pending_refs.append((a, r.group("ref")))
                elif r := _ANNIV.match(rest):
                    n = parse_ordinal(r.group("ord")) or 1
                    a = Anchor(key, name, c.id, s0 + m.start(), s0 + rest_at + r.end(), "", "anniversary",
                               qty=Quantity(n, n, None, r.group("ord")), unit="year")
                    pending_refs.append((a, r.group("ref")))
                elif r := _ALIAS.match(rest):
                    a = Anchor(key, name, c.id, s0 + m.start(), s0 + rest_at + r.end(), "", "alias")
                    pending_refs.append((a, r.group("ref")))
                if a:
                    a.text = text[a.start:a.end]
                    add(a)
            for m in _TERM.finditer(sent):
                q = parse_quantity(m.group("n"))
                if not q:
                    continue
                months = q.value * (12 if m.group("unit").lower().startswith("year") else 1)
                a = Anchor(EXPIRATION, "Expiration Date", c.id, s0 + m.start(), s0 + m.end(),
                           sent[m.start():m.end()], "term", qty=q, unit="year" if months == 12 * q.value else "month",
                           term_months=months)
                start = m.group("start")
                sd = find_dates(start, order)
                if sd:
                    a.fixed = sd[0].date
                    add(a)
                else:
                    add(a)
                    pending_refs.append((a, start))
            for m in _EXPIRE.finditer(sent):
                dm = find_dates(sent[m.end():], order)
                if dm and dm[0].start == 0:
                    add(Anchor(EXPIRATION, "Expiration Date", c.id, s0 + m.start(), s0 + m.end() + dm[0].end,
                               sent[m.start():m.end() + dm[0].end], "absolute", fixed=dm[0].date))

    aset = AnchorSet(anchors, consumed)
    names = set(anchors)
    for a, ref_text in pending_refs:
        ref = classify_ref(ref_text, names - {a.key})
        if ref.kind in ("anchor", "unresolved"):
            a.base = ref.key
        else:
            a.issues.append(f'"{ref_text.strip()}" is an event, not a date; cannot place it on a calendar')
    return aset


def resolve(aset: AnchorSet, cal: BusinessCalendar, leap_policy: str = "clamp") -> AnchorSet:
    """Find cycles, then resolve every anchor whose chain ends at a stated date."""
    anchors = aset.anchors
    for a in anchors.values():
        if a.base and a.base not in anchors:
            aset.missing.setdefault(a.base, []).append(a.key)

    color: dict[str, int] = {}
    stack: list[str] = []

    def dfs(k: str) -> None:
        color[k] = 1
        stack.append(k)
        nxt = anchors[k].base
        if nxt in anchors:
            if color.get(nxt) == 1:
                cyc = stack[stack.index(nxt):]
                aset.cycles.append(list(cyc))
            elif not color.get(nxt):
                dfs(nxt)
        stack.pop()
        color[k] = 2

    for k in sorted(anchors):
        if not color.get(k):
            dfs(k)
    for cyc in aset.cycles:
        loop = " -> ".join(anchors[k].name for k in [*cyc, cyc[0]])
        for k in cyc:
            anchors[k].status = "cycle"
            anchors[k].issues.append(f"circular definition: {loop}")

    def visit(k: str) -> date | None:
        a = anchors[k]
        if a.status != "pending":
            return a.date
        where = f"(defined in {a.clause_id}: \"{_short(a.text)}\")"
        if a.kind == "absolute":
            a.date, a.status = a.fixed, "resolved"
            a.steps.append(f"{a.name} = {a.date.isoformat()}, stated directly {where}")
            return a.date
        base_date, base_name = a.fixed, "the stated start date"
        if a.base:
            if a.base not in anchors:
                a.status = "unresolved"
                a.issues.append(f'depends on "{a.base}", which is never defined')
                return None
            base_date, base_name = visit(a.base), anchors[a.base].name
            if base_date is None:
                a.status = "unresolved"
                a.issues.append(f"depends on {base_name}, which could not be resolved")
                return None
        if base_date is None:
            a.status = "unresolved"
            return None
        if a.kind == "alias":
            a.date = base_date
            a.steps.append(f"{a.name} = {base_name} = {base_date.isoformat()} {where}")
        elif a.kind == "term":
            end = add_months(base_date, a.term_months or 0, leap_policy) - timedelta(days=1)
            a.date = end
            length = a.qty.describe() if a.qty else str(a.term_months)
            plural = "" if a.qty and a.qty.value == 1 else "s"
            a.steps.append(f"Term: {length} {a.unit}{plural} starting on {base_name} ({base_date.isoformat()}) {where}")
            a.steps.append(f"Expiration Date = {base_date.isoformat()} + {a.term_months} months - 1 day"
                           f" = {end.isoformat()}"
                           " (a term ends the day before its anniversary)")
        else:
            q = a.qty
            assert q is not None
            if q.conflict:
                a.issues.append(q.describe())
            out, line = shift(base_date, q.value, a.unit or "day", a.direction, cal, leap_policy)
            a.date = out
            a.steps.append(f"Number: {q.describe()}" if a.kind == "relative" else f"Anniversary number: {q.value}")
            a.steps.append(f"{a.name} = {base_name}: {line} {where}")
        a.status = "conflict" if a.qty and a.qty.conflict else "resolved"
        return a.date

    for k in sorted(anchors):
        visit(k)
    return aset


def chain_steps(aset: AnchorSet, key: str | None) -> list[str]:
    """Explanation steps for an anchor, base first."""
    out: list[str] = []
    seen: set[str] = set()
    while key and key in aset.anchors and key not in seen:
        seen.add(key)
        out = aset.anchors[key].steps + out
        key = aset.anchors[key].base
    return out


def _short(s: str, n: int = 90) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 3] + "..."
