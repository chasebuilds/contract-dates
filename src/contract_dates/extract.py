"""The pipeline: clauses -> anchors -> deadline expressions -> dates, types, parties, explanations."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .anchors import (
    EXPIRATION,
    REF,
    UNIT,
    AnchorSet,
    Ref,
    chain_steps,
    classify_ref,
    find_anchors,
    norm_key,
    resolve,
    unit_of,
)
from .classify import NaiveBayes, classify
from .clauses import Clause, segment, sentence_spans
from .datemath import add_months, add_years, last_business_day, last_day, roll_forward, shift
from .dateparse import MONTH_DAY, find_dates, parse_month_day
from .holidays import BusinessCalendar
from .numbers import ORDINAL, QTY, Quantity, ordinal_suffix, parse_ordinal, parse_quantity
from .parties import detect_party, find_roles
from .readers import Block, read_blocks, text_blocks

IC = re.I
LEAD = (r"(?P<lead>(?:within|no\s+later\s+than|not\s+later\s+than|not\s+less\s+than|no\s+less\s+than|at\s+least"
        r"|no\s+fewer\s+than|not\s+fewer\s+than|on\s+or\s+before\s+the\s+date\s+that\s+is|on\s+the\s+date\s+that\s+is"
        r"|for|a\s+period\s+of)\s+)?")
BEFORE = r"prior\s+to|before|preceding|in\s+advance\s+of"
RELATIVE = re.compile(rf"{LEAD}(?P<n>{QTY})\s+{UNIT}['’]?\s+(?P<dir>after|following|from|of|{BEFORE})\s+{REF}", IC)
RENEW = re.compile(
    rf"automatic(?:ally)?\s+(?:renew|extend)\w*\b[^.]*?\b(?:for\s+)?(?:(?:successive|additional|consecutive|further"
    rf"|subsequent)\s+)*(?P<len>{QTY})[\s-]+(?P<unit>year|month)s?\b", IC)
NOTICE_BEFORE_END = re.compile(
    rf"{LEAD}(?P<n>{QTY})\s+{UNIT}['’]?\s+(?:(?:prior\s+)?(?:written\s+)?notice\s+)?(?:{BEFORE})\s+(?:the\s+)?"
    r"(?:end|expiration|expiry)\s+of\s+(?:the\s+|this\s+)?[\w\- ]{0,40}?(?:term|period|agreement)\b", IC)
NOTICE_EVENT = re.compile(
    rf"upon\s+(?:at\s+least\s+)?(?P<n>{QTY})\s+{UNIT}['’]?\s+(?:prior\s+|advance\s+)?(?:written\s+)?notice", IC)
NET = re.compile(rf"\bnet\s+(?P<n>{QTY})(?:\s+days\b)?", IC)
MONTHLY = re.compile(
    rf"\bon\s+(?:or\s+before\s+)?the\s+(?P<ord>{ORDINAL})\s+(?P<bus>business\s+)?day\s+of\s+(?:each|every)\s+"
    r"(?:calendar\s+)?month\b", IC)
ANNIV = re.compile(rf"\bon\s+(?:each|every)\s+anniversary\s+of\s+{REF}", IC)
ANNUAL = re.compile(
    rf"\b(?:annually|each\s+year|every\s+year),?\s+(?:on|by)\s+(?:or\s+before\s+)?(?P<md>{MONTH_DAY})\b"
    rf"|\bon\s+(?:or\s+before\s+)?(?P<md2>{MONTH_DAY})\s+of\s+(?:each|every)\s+(?:calendar\s+)?year\b", IC)
ROLL_RULE = re.compile(r"not\s+a\s+Business\s+Day[^.]{0,160}?(?:next|following)\s+(?:succeeding\s+)?Business\s+Day", IC)


@dataclass
class Settings:
    date_order: str = "US"
    holidays: str = "us-federal"
    extra_holidays: tuple[date, ...] = ()
    horizon_years: int = 3
    as_of: date | None = None
    leap_policy: str = "clamp"
    use_classifier: bool = True


@dataclass
class Deadline:
    id: str
    clause_id: str
    clause_title: str
    start: int
    end: int
    text: str
    sentence: str
    kind: str  # absolute | relative | recurring | renewal | event
    status: str  # resolved | conflict | unresolved | event
    dates: list[str] = field(default_factory=list)
    date: str | None = None
    anchor: str | None = None
    obligation: str = "other"
    confidence: float = 0.0
    type_source: str = ""
    party: str | None = None
    issues: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    sent_start: int = 0


@dataclass
class Result:
    source: str
    settings: Settings
    clauses: list[Clause]
    anchors: AnchorSet
    deadlines: list[Deadline]
    issues: list[str]
    as_of: date | None
    series_start: date | None
    horizon_end: date | None
    roll_forward: bool
    roles: list[str]

    def review(self) -> list[dict]:
        """Everything a person must look at: conflicts, unresolved anchors, cycles, missing definitions."""
        out = []
        for d in self.deadlines:
            if d.status in ("conflict", "unresolved"):
                out.append({"what": d.status, "where": d.clause_title, "deadline": d.id, "text": d.text,
                            "why": "; ".join(d.issues)})
        for key, users in sorted(self.anchors.missing.items()):
            out.append({"what": "undefined anchor", "where": ", ".join(sorted(users)), "deadline": None,
                        "text": key, "why": f'"{key}" is used but never defined'})
        for cyc in self.anchors.cycles:
            names = [self.anchors.anchors[k].name for k in cyc]
            out.append({"what": "cycle", "where": self.anchors.anchors[cyc[0]].clause_id, "deadline": None,
                        "text": " -> ".join([*names, names[0]]), "why": "anchors are defined in terms of each other"})
        for issue in self.issues:
            out.append({"what": "note", "where": "", "deadline": None, "text": "", "why": issue})
        return out

    def to_dict(self) -> dict:
        s = asdict(self.settings)
        s["extra_holidays"] = [d.isoformat() for d in self.settings.extra_holidays]
        s["as_of"] = self.settings.as_of.isoformat() if self.settings.as_of else None
        anchors = []
        for a in self.anchors.anchors.values():
            anchors.append({"key": a.key, "name": a.name, "clause_id": a.clause_id, "kind": a.kind, "base": a.base,
                            "date": a.date.isoformat() if a.date else None, "status": a.status, "text": a.text,
                            "issues": a.issues, "steps": a.steps})
        return {
            "source": self.source, "settings": s,
            "as_of": _iso(self.as_of), "series_start": _iso(self.series_start), "horizon_end": _iso(self.horizon_end),
            "roll_forward_rule": self.roll_forward, "parties": self.roles_found(),
            "anchors": anchors, "missing_anchors": {k: sorted(v) for k, v in sorted(self.anchors.missing.items())},
            "cycles": self.anchors.cycles,
            "deadlines": [asdict(d) for d in self.deadlines],
            "review": self.review(),
            "clauses": [asdict(c) for c in self.clauses],
        }

    def roles_found(self) -> list[str]:
        used = {d.party for d in self.deadlines if d.party}
        return sorted(used)


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _short(s: str, n: int = 100) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 3] + "..."


class _Ctx:
    def __init__(self, settings: Settings, aset: AnchorSet, cal: BusinessCalendar, roll: bool):
        self.s, self.aset, self.cal, self.roll = settings, aset, cal, roll
        A = aset.anchors
        start = next((A[k] for k in ("commencement date", "effective date") if k in A and A[k].date), None)
        if start is None:
            dated = sorted((a for a in A.values() if a.date), key=lambda a: a.date)
            start = dated[0] if dated else None
        self.series_start = start.date if start else None
        self.series_start_name = start.name if start else None
        eff = A.get("effective date")
        self.as_of = settings.as_of or (eff.date if eff and eff.date else self.series_start)
        self.horizon_end = add_years(self.as_of, settings.horizon_years) if self.as_of else None
        self.renew_months: int | None = None

    def window(self, dates: list[date], steps: list[str], roll: bool = True, clip: bool = True) -> list[date]:
        if roll and self.roll:
            rolled = [roll_forward(d, self.cal) for d in dates]
            moved = [(a, b) for a, b in zip(dates, rolled, strict=True) if a != b]
            if moved:
                steps.append("Business-day convention in this contract: " + ", ".join(
                    f"{a.isoformat()} -> {b.isoformat()}" for a, b in moved[:6]) + (" ..." if len(moved) > 6 else ""))
            dates = rolled
        if not clip or self.series_start is None or self.horizon_end is None:
            return dates
        return [d for d in dates if self.series_start <= d <= self.horizon_end]

    def term_ends(self) -> list[date]:
        """End of the initial term, then of each renewal term, up to well past the horizon."""
        exp = self.aset.anchors.get(EXPIRATION)
        if not exp or not exp.date or self.horizon_end is None:
            return []
        L = self.renew_months
        if not L:
            return [exp.date]
        start = exp.fixed if exp.kind == "term" and exp.fixed else None
        if exp.kind == "term" and exp.base and exp.base in self.aset.anchors:
            start = self.aset.anchors[exp.base].date
        out, k = [], 0
        limit = add_years(self.horizon_end, 2)
        while k < 400:
            if start and exp.term_months is not None:
                e = add_months(start, exp.term_months + k * L, self.s.leap_policy) - timedelta(days=1)
            else:
                e = add_months(exp.date + timedelta(days=1), k * L, self.s.leap_policy) - timedelta(days=1)
            if e > limit:
                break
            out.append(e)
            k += 1
        return out


def _primary(dates: list[date], as_of: date | None) -> date | None:
    if not dates:
        return None
    if as_of:
        later = [d for d in dates if d >= as_of]
        if later:
            return later[0]
    return dates[-1]


def _anchor_date(ctx: _Ctx, ref: Ref, d: Deadline) -> date | None:
    A, steps, issues = ctx.aset.anchors, d.steps, d.issues
    if ref.kind == "unresolved" or (ref.kind == "anchor" and ref.key not in A):
        users = ctx.aset.missing.setdefault(ref.key, [])
        if d.clause_id not in users:
            users.append(d.clause_id)
        issues.append(f'"{ref.text.strip()}" is never defined in this document')
        return None
    a = A[ref.key]
    if a.status == "cycle":
        issues.append(f"{a.name} is part of a circular definition")
        return None
    if a.date is None:
        issues.append(f"{a.name} could not be resolved: " + "; ".join(a.issues))
        return None
    steps.extend(chain_steps(ctx.aset, a.key))
    return a.date


def _series_monthly(ctx: _Ctx, ordinal: int, business: bool) -> list[date]:
    if ctx.series_start is None or ctx.horizon_end is None:
        return []
    y, m, out = ctx.series_start.year, ctx.series_start.month, []
    while date(y, m, 1) <= ctx.horizon_end:
        if business:
            if ordinal == -1:
                d = last_business_day(y, m, ctx.cal)
            else:
                d, n = date(y, m, 1) - timedelta(days=1), 0
                while n < ordinal:
                    d += timedelta(days=1)
                    n += ctx.cal.is_business_day(d)
        else:
            d = date(y, m, last_day(y, m) if ordinal == -1 else min(ordinal, last_day(y, m)))
        out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _period_ends(ctx: _Ctx, unit: str) -> list[date]:
    if ctx.series_start is None or ctx.horizon_end is None:
        return []
    step = {"month": 1, "quarter": 3, "year": 12}[unit]
    s = ctx.series_start
    first_month = {"month": s.month, "quarter": ((s.month - 1) // 3) * 3 + 3, "year": 12}[unit]
    y, m, out = s.year, first_month, []
    while date(y, m, 1) <= ctx.horizon_end:
        out.append(date(y, m, last_day(y, m)))
        y, m = divmod((y * 12 + m - 1) + step, 12)
        m += 1
    return out


def extract_blocks(blocks: list[Block], source: str = "<text>", settings: Settings | None = None,
                   model: NaiveBayes | None = None) -> Result:
    s = settings or Settings()
    cal = BusinessCalendar(s.holidays, s.extra_holidays)
    clauses = segment(blocks)
    full = "\n".join(c.text for c in clauses)
    aset = resolve(find_anchors(clauses, s.date_order), cal, s.leap_policy)
    roll = bool(ROLL_RULE.search(full))
    ctx = _Ctx(s, aset, cal, roll)
    roles = find_roles(full)
    issues: list[str] = []
    if roll:
        issues.append("This contract moves dates that fall on a non-business day to the next business day; "
                      "computed deadlines (not stated dates) are rolled forward.")
    for c in clauses:
        for s0, s1 in sentence_spans(c.text):
            m = RENEW.search(c.text[s0:s1])
            if m and (q := parse_quantity(m.group("len"))):
                ctx.renew_months = q.value * (12 if m.group("unit").lower() == "year" else 1)
                break
        if ctx.renew_months:
            break
    if ctx.series_start is None:
        issues.append("No anchor date resolved; recurring obligations cannot be placed on a calendar.")

    deadlines: list[Deadline] = []
    for c in clauses:
        occupied = list(aset.consumed.get(c.id, []))
        for s0, s1 in sentence_spans(c.text):
            sent = c.text[s0:s1]
            for d in _sentence_items(ctx, c, sent, s0, occupied):
                deadlines.append(d)

    for i, d in enumerate(sorted(deadlines, key=lambda d: (int(d.clause_id[1:]), d.start)), 1):
        d.id = f"d{i:02d}"
        d.party = detect_party(d.sentence, d.start - d.sent_start, roles)
        d.obligation, d.confidence, d.type_source = classify(d.sentence, s.use_classifier, model)
        d.steps.insert(0, f'Found in {d.clause_title}: "{_short(d.text, 140)}"')
        d.steps.append(f"Type: {d.obligation} ({d.type_source}, confidence {d.confidence:.2f}); "
                       f"who acts: {d.party or 'not stated'}")
    deadlines.sort(key=lambda d: d.id)
    for c in clauses:
        for dm in find_dates(c.text, s.date_order):
            issues.extend(f"{c.title()}: {x}" for x in dm.issues)
    return Result(source, s, clauses, aset, deadlines, issues, ctx.as_of, ctx.series_start, ctx.horizon_end,
                  roll, roles)


def _free(occupied: list[tuple[int, int]], a: int, b: int) -> bool:
    return all(b <= x or a >= y for x, y in occupied)


SERIES_START = re.compile(rf"\b(?:starting|beginning|commencing)\s+(?:on|with)\s+{REF}", IC)


def _sentence_items(ctx: _Ctx, c: Clause, sent: str, s0: int, occupied: list[tuple[int, int]]) -> list[Deadline]:
    """'Starting on the Rent Commencement Date, Tenant shall pay ... each month' moves this sentence's series start."""
    saved = ctx.series_start, ctx.series_start_name
    m = SERIES_START.search(sent)
    if m:
        ref = classify_ref(m.group("ref"), ctx.aset.anchors)
        a = ctx.aset.anchors.get(ref.key) if ref.kind == "anchor" else None
        if a and a.date:
            ctx.series_start, ctx.series_start_name = a.date, a.name
    try:
        return _items(ctx, c, sent, s0, occupied)
    finally:
        ctx.series_start, ctx.series_start_name = saved


def _items(ctx: _Ctx, c: Clause, sent: str, s0: int, occupied: list[tuple[int, int]]) -> list[Deadline]:
    out: list[Deadline] = []

    def make(m_start: int, m_end: int, kind: str) -> Deadline:
        a, b = s0 + m_start, s0 + m_end
        occupied.append((a, b))
        d = Deadline("", c.id, c.title(), a, b, c.text[a:b], sent, kind, "resolved", sent_start=s0)
        out.append(d)
        return d

    def qty(text: str, d: Deadline) -> Quantity | None:
        q = parse_quantity(text)
        if q is None:
            return None
        d.steps.append(f"Number: {q.describe()}")
        if q.conflict:
            d.status = "conflict"
            d.issues.append(q.describe())
        return q

    def finish(d: Deadline, dates: list[date]) -> None:
        dates = sorted(set(dates))
        d.dates = [x.isoformat() for x in dates]
        p = _primary(dates, ctx.as_of)
        d.date = p.isoformat() if p else None
        if len(dates) > 1:
            d.steps.append(f"Series: {len(dates)} dates from {dates[0].isoformat()} to {dates[-1].isoformat()} "
                           f"(window {ctx.series_start} to {ctx.horizon_end}); next on or after "
                           f"{ctx.as_of}: {d.date}")
        if not dates and d.status != "unresolved":
            d.status = "unresolved"
            d.issues.append("no date falls inside the calendar window")

    # 1. auto-renewal with its notice deadline
    rm = RENEW.search(sent)
    if rm and _free(occupied, s0 + rm.start(), s0 + rm.end()):
        nm = NOTICE_BEFORE_END.search(sent)
        span = nm or rm
        d = make(span.start(), span.end(), "renewal")
        occupied.append((s0 + rm.start(), s0 + rm.end()))
        L = parse_quantity(rm.group("len"))
        d.steps.append(f'Renewal: "{_short(rm.group(0), 120)}" = successive terms of {ctx.renew_months} months'
                       + (f" ({L.describe()})" if L else ""))
        d.anchor = "Expiration Date"
        ends = ctx.term_ends()
        if not ends:
            d.status = "unresolved"
            d.issues.append("the end of the initial term is not known, so renewal dates cannot be computed")
        else:
            d.steps.extend(chain_steps(ctx.aset, EXPIRATION))
            more = " ..." if len(ends) > 6 else ""
            d.steps.append("Term ends: " + ", ".join(e.isoformat() for e in ends[:6]) + more)
            if nm:
                q = qty(nm.group("n"), d)
                unit = unit_of(nm.group("bus"), nm.group("unit"))
                shifted = [shift(e, q.value, unit, -1, ctx.cal, ctx.s.leap_policy) for e in ends]
                dates = [x for x, _ in shifted]
                d.steps.append(f"Notice deadline for each term = term end - {q.value} {unit.replace('_', ' ')}s "
                               f"(first: {shifted[0][1]})")
                finish(d, ctx.window(dates, d.steps, unit != "business_day"))
            else:
                finish(d, ctx.window(ends, d.steps, False))

    # 2. recurring patterns
    for m in MONTHLY.finditer(sent):
        if not _free(occupied, s0 + m.start(), s0 + m.end()):
            continue
        d = make(m.start(), m.end(), "recurring")
        n = parse_ordinal(m.group("ord")) or 1
        bus = bool(m.group("bus"))
        which = "last" if n == -1 else ordinal_suffix(n)
        d.steps.extend(chain_steps(ctx.aset, norm_key(ctx.series_start_name or "")))
        d.steps.append(f"Monthly: the {which}{' business' if bus else ''} day of each month, "
                       f"starting from {ctx.series_start_name} ({ctx.series_start})"
                       + ("; short months use their last day" if n > 28 and not bus else ""))
        finish(d, ctx.window(_series_monthly(ctx, n, bus), d.steps, not bus))
    for m in ANNIV.finditer(sent):
        if not _free(occupied, s0 + m.start(), s0 + m.end()):
            continue
        d = make(m.start(), m.end(), "recurring")
        ref = classify_ref(m.group("ref"), ctx.aset.anchors)
        d.anchor = ref.text.strip()
        base = _anchor_date(ctx, ref, d) if ref.kind == "anchor" or ref.kind == "unresolved" else None
        if base is None:
            d.status = "unresolved"
            if ref.kind == "event":
                d.issues.append(f'"{ref.text.strip()}" is not a defined date')
            finish(d, [])
            continue
        dates, k = [], 1
        while ctx.horizon_end and (x := add_years(base, k, ctx.s.leap_policy)) <= ctx.horizon_end:
            dates.append(x)
            k += 1
        clamp = " (Feb 29 anniversaries fall on Feb 28 in common years)" if base.month == 2 and base.day == 29 else ""
        d.steps.append(f"Anniversaries of {base.isoformat()}: base + 1, 2, 3 ... years{clamp}")
        finish(d, ctx.window(dates, d.steps))
    for m in ANNUAL.finditer(sent):
        if not _free(occupied, s0 + m.start(), s0 + m.end()):
            continue
        d = make(m.start(), m.end(), "recurring")
        mo, dy = parse_month_day(m.group("md") or m.group("md2"))
        dates = []
        if ctx.series_start and ctx.horizon_end:
            years = range(ctx.series_start.year, ctx.horizon_end.year + 1)
            dates = [date(y, mo, min(dy, last_day(y, mo))) for y in years]
        d.steps.append(f"Every year on month {mo}, day {dy}")
        finish(d, ctx.window(dates, d.steps))

    # 3. relative offsets
    for m in RELATIVE.finditer(sent):
        if not _free(occupied, s0 + m.start(), s0 + m.end()):
            continue
        d = make(m.start(), m.end(), "relative")
        q = qty(m.group("n"), d)
        if q is None:
            continue
        unit = unit_of(m.group("bus"), m.group("unit"))
        direction = -1 if re.match(BEFORE, m.group("dir"), IC) else 1
        ref = classify_ref(m.group("ref"), ctx.aset.anchors)
        d.anchor = ref.text.strip()
        if ref.kind == "event":
            d.kind, d.status = "event", ("conflict" if d.status == "conflict" else "event")
            d.steps.append(f'Relative to an event ("{ref.text.strip()}"), not a calendar date: '
                           f"{q.value} {unit.replace('_', ' ')}s {'before' if direction < 0 else 'after'} it")
            continue
        if ref.kind == "period":
            d.kind = "recurring"
            ends = _period_ends(ctx, ref.key)
            d.steps.append(f"Each {ref.key} end + {q.value} {unit.replace('_', ' ')}s")
            dates = [shift(e, q.value, unit, direction, ctx.cal, ctx.s.leap_policy)[0] for e in ends]
            finish(d, ctx.window(dates, d.steps, unit != "business_day"))
            continue
        if ref.kind == "then_current":
            ends = ctx.term_ends()
            if not ends:
                d.status = "unresolved"
                d.issues.append("the end of the term is not known")
                finish(d, [])
                continue
            d.kind = "recurring" if len(ends) > 1 else "relative"
            d.steps.extend(chain_steps(ctx.aset, EXPIRATION))
            d.steps.append("Then-current term ends: " + ", ".join(e.isoformat() for e in ends[:6]))
            dates = [shift(e, q.value, unit, direction, ctx.cal, ctx.s.leap_policy)[0] for e in ends]
            finish(d, ctx.window(dates, d.steps, unit != "business_day"))
            continue
        base = _anchor_date(ctx, ref, d)
        if base is None:
            d.status = "unresolved"
            finish(d, [])
            continue
        x, line = shift(base, q.value, unit, direction, ctx.cal, ctx.s.leap_policy)
        d.steps.append(line)
        finish(d, ctx.window([x], d.steps, unit != "business_day", clip=False))

    # 4. event-relative rules: "upon 30 days' notice", "net 30"
    for rx, label in ((NOTICE_EVENT, "notice"), (NET, "invoice date")):
        for m in rx.finditer(sent):
            if not _free(occupied, s0 + m.start(), s0 + m.end()):
                continue
            d = make(m.start(), m.end(), "event")
            q = qty(m.group("n"), d)
            d.anchor = label
            if d.status != "conflict":
                d.status = "event"
            if q:
                d.steps.append(f"Relative to an event ({label}), not a calendar date: {q.value} days")

    # 5. stated dates
    for dm in find_dates(sent, ctx.s.date_order):
        if not _free(occupied, s0 + dm.start, s0 + dm.end):
            continue
        d = make(dm.start, dm.end, "absolute")
        d.dates, d.date = [dm.date.isoformat()], dm.date.isoformat()
        d.issues.extend(dm.issues)
        d.steps.append(f"Stated date: {dm.date.isoformat()}")
    return out


def extract_text(text: str, source: str = "<text>", settings: Settings | None = None, markdown: bool = False,
                 model: NaiveBayes | None = None) -> Result:
    return extract_blocks(text_blocks(text, markdown=markdown), source, settings, model)


def extract_file(path: str | Path, settings: Settings | None = None, model: NaiveBayes | None = None) -> Result:
    p = Path(path)
    return extract_blocks(read_blocks(p), p.name, settings, model)
