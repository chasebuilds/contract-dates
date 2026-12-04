"""Command line: extract, calendar, explain, generate, eval."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import __version__
from .extract import Result, Settings, extract_file


def _settings(a: argparse.Namespace) -> Settings:
    return Settings(
        date_order=a.date_order, holidays=a.holidays,
        extra_holidays=tuple(sorted(date.fromisoformat(x) for x in a.extra_holiday or [])),
        horizon_years=a.horizon, as_of=date.fromisoformat(a.as_of) if a.as_of else None,
        leap_policy=a.leap, use_classifier=not a.rules_only)


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("file", help="contract: .docx, .pdf (text layer), .txt or .md")
    g = p.add_argument_group("date rules")
    g.add_argument("--date-order", choices=["US", "EU"], default="US", help="how to read 03/01/2027 (default US)")
    g.add_argument("--holidays", choices=["us-federal", "none"], default="us-federal",
                   help="holiday set for business-day counts")
    g.add_argument("--extra-holiday", action="append", metavar="YYYY-MM-DD", help="add a non-business day (repeat)")
    g.add_argument("--horizon", type=int, default=3, metavar="YEARS",
                   help="expand recurring and renewal dates this many years past the as-of date (default 3)")
    g.add_argument("--as-of", metavar="YYYY-MM-DD", help="calendar start; default is the Effective Date")
    g.add_argument("--leap", choices=["clamp", "roll"], default="clamp",
                   help="Jan 31 + 1 month: clamp to Feb 28/29 (default) or roll to Mar 1")
    g.add_argument("--rules-only", action="store_true", help="type obligations with keyword rules only")


def _write(text: str, out: str | None) -> None:
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def _table(r: Result) -> str:
    rows = [("ID", "NEXT DATE", "TYPE", "WHO", "STATUS", "TEXT")]
    for d in r.deadlines:
        n = f"{d.date or '-'}" + (f" (+{len(d.dates) - 1})" if len(d.dates) > 1 else "")
        text = d.text if len(d.text) <= 60 else d.text[:57] + "..."
        rows.append((d.id, n, d.obligation, d.party or "-", d.status, text))
    widths = [max(len(r[i]) for r in rows) for i in range(5)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row[:5], widths, strict=True)) + "  " + row[5] for row in rows]
    review = r.review()
    if review:
        lines += ["", f"{len(review)} item(s) need review:"]
        lines += [f"  - [{x['what']}] {x['text']} {x['why']}".rstrip() for x in review]
    return "\n".join(lines) + "\n"


def cmd_extract(a: argparse.Namespace) -> int:
    r = extract_file(a.file, _settings(a))
    from .outputs import to_csv, to_json

    fmt = a.format or (Path(a.out).suffix.lstrip(".") if a.out else "table")
    text = {"json": to_json, "csv": to_csv}.get(fmt, _table)(r)
    _write(text, a.out)
    if a.html:
        from .report import render

        _write(render(r), a.html)
    return 2 if a.fail_on_review and r.review() else 0


def cmd_calendar(a: argparse.Namespace) -> int:
    from .outputs import to_ics

    r = extract_file(a.file, _settings(a))
    days = tuple(int(x) for x in a.remind.split(",") if x.strip()) if a.remind else ()
    _write(to_ics(r, days, not a.no_anchors), a.out)
    return 0


def cmd_explain(a: argparse.Namespace) -> int:
    r = extract_file(a.file, _settings(a))
    q = (a.query or "").lower()
    hits = [d for d in r.deadlines if not q or d.id == q or q in d.text.lower() or q in d.sentence.lower()]
    anchors = [x for x in r.anchors.anchors.values() if q and q in x.name.lower()]
    if not hits and not anchors:
        print(f"nothing matches {a.query!r}; try a deadline id such as d01", file=sys.stderr)
        return 1
    out = []
    for x in anchors:
        out.append(f"{x.name}: {x.date or x.status}")
        out += [f"  {i}. {s}" for i, s in enumerate(x.steps, 1)] + [f"  ! {s}" for s in x.issues]
    for d in hits:
        out.append(f"{d.id}  {d.date or d.status}  [{d.obligation}]  {d.party or 'party not stated'}")
        out += [f"  {i}. {s}" for i, s in enumerate(d.steps, 1)] + [f"  ! {s}" for s in d.issues]
        if len(d.dates) > 1:
            out.append("  dates: " + ", ".join(d.dates))
        out.append("")
    sys.stdout.write("\n".join(out).rstrip() + "\n")
    return 0


def cmd_generate(a: argparse.Namespace) -> int:
    from .synth import KINDS, generate, write_contract

    kinds = KINDS if a.kind == "all" else (a.kind,)
    for k in kinds:
        for i in range(a.count):
            path = write_contract(generate(k, a.seed + i, a.split), a.out, a.format)
            print(path.as_posix())
    return 0


def cmd_eval(a: argparse.Namespace) -> int:
    from .evaluate import run, to_markdown

    r = run(a.per_kind, a.seed, a.split)
    md = to_markdown(r)
    if a.markdown:
        _write(md, a.markdown)
    if a.json:
        _write(json.dumps(r, indent=2) + "\n", a.json)
    if not a.markdown and not a.json:
        sys.stdout.write(md)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="contract-dates", description="Extract deadlines and key dates from contracts.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract", help="deadlines table (table, json or csv) and optional HTML report")
    _common(e)
    e.add_argument("--format", choices=["table", "json", "csv"])
    e.add_argument("-o", "--out", help="write here instead of stdout (format from extension)")
    e.add_argument("--html", metavar="PATH", help="also write the HTML report")
    e.add_argument("--fail-on-review", action="store_true", help="exit 2 if anything needs review")
    e.set_defaults(func=cmd_extract)
    c = sub.add_parser("calendar", help="ICS calendar with reminders")
    _common(c)
    c.add_argument("-o", "--out", help="output .ics (default stdout)")
    c.add_argument("--remind", default="14,3", help="reminder days before each deadline, comma separated")
    c.add_argument("--no-anchors", action="store_true", help="leave out key dates such as the Effective Date")
    c.set_defaults(func=cmd_calendar)
    x = sub.add_parser("explain", help="show step by step how a date was computed")
    _common(x)
    x.add_argument("query", nargs="?", help="deadline id (d03), anchor name, or text to search")
    x.set_defaults(func=cmd_explain)
    g = sub.add_parser("generate", help="write synthetic contracts with ground truth")
    g.add_argument("-o", "--out", default="out/contracts")
    g.add_argument("--kind", default="all", choices=["all", "lease", "saas", "vendor", "nda", "equipment"])
    g.add_argument("--count", type=int, default=1)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--format", choices=["txt", "md", "docx"], default="txt")
    g.add_argument("--split", choices=["all", "train", "test"], default="all")
    g.set_defaults(func=cmd_generate)
    v = sub.add_parser("eval", help="score against a generated corpus")
    v.add_argument("--per-kind", type=int, default=20)
    v.add_argument("--seed", type=int, default=0)
    v.add_argument("--split", choices=["all", "train", "test"], default="test")
    v.add_argument("--markdown", metavar="PATH")
    v.add_argument("--json", metavar="PATH")
    v.set_defaults(func=cmd_eval)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    a = build_parser().parse_args(argv)
    try:
        return a.func(a)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"contract-dates: {exc}", file=sys.stderr)
        return 1
