"""Self-contained frosted-glass HTML report: overview + timeline, deadlines, anchor graph, clauses, review."""

from __future__ import annotations

import html
from collections import Counter, defaultdict
from datetime import date

from .anchors import norm_key
from .extract import Deadline, Result

TYPE_ORDER = ["payment", "notice", "insurance", "reporting", "delivery", "renewal", "termination",
              "confidentiality_survival", "other"]
TYPE_LABEL = {"confidentiality_survival": "survival"}
esc = html.escape


def _tl(t: str) -> str:
    return TYPE_LABEL.get(t, t)


def _status_pill(s: str) -> str:
    cls = {"resolved": "good", "event": "flat", "conflict": "bad", "unresolved": "warn", "cycle": "bad"}.get(s, "flat")
    return f'<span class="pill {cls}">{esc(s)}</span>'


# ---- timeline -----------------------------------------------------------------------------------

def timeline_svg(r: Result) -> str:
    pts = [(date.fromisoformat(x), d) for d in r.deadlines for x in d.dates if d.status in ("resolved", "conflict")]
    if not pts:
        return '<p class="note">No dated deadlines to plot.</p>'
    lo = min([r.series_start or pts[0][0], *[p[0] for p in pts]])
    hi = max(p[0] for p in pts)
    if r.horizon_end and hi > r.horizon_end:
        hi = max(r.horizon_end, *[p[0] for p in pts if p[1].kind not in ("recurring", "renewal")])
    lanes = [t for t in TYPE_ORDER if any(d.obligation == t for _, d in pts)]
    W, left, right, top, lane_h = 1100, 118, 24, 62, 34
    H = top + lane_h * len(lanes) + 34
    span = max(1, (hi - lo).days)

    def x(d: date) -> float:
        return left + (W - left - right) * (d - lo).days / span

    out = [f'<svg class="tl" viewBox="0 0 {W} {H}" role="img" aria-label="Timeline of deadlines by type">']
    for y in range(lo.year, hi.year + 2):
        d0 = date(y, 1, 1)
        if lo <= d0 <= hi:
            out.append(f'<line class="grid" x1="{x(d0):.1f}" x2="{x(d0):.1f}" y1="{top - 8}" y2="{H - 26}"/>'
                       f'<text class="axis" x="{x(d0):.1f}" y="{H - 10}" text-anchor="middle">{y}</text>')
    last_x, row = -999.0, 0
    for a in sorted((a for a in r.anchors.anchors.values() if a.date and a.status == "resolved"), key=lambda a: a.date):
        if not lo <= a.date <= hi:
            continue
        ax = x(a.date)
        row = 1 - row if ax - last_x < 120 else 0
        last_x = ax
        ly = top - 16 - 15 * row
        anchor_side = 'text-anchor="end" ' if ax > W - 140 else ""
        lx = ax - 4 if anchor_side else ax + 4
        out.append(f'<line class="anc-line" x1="{ax:.1f}" x2="{ax:.1f}" y1="{ly + 4}" y2="{H - 26}"/>'
                   f'<text class="anc-lbl" {anchor_side}x="{lx:.1f}" y="{ly}" data-t="{esc(a.name)}: {a.date}">'
                   f"{esc(a.name.replace(' Date', ''))}</text>")
    for i, t in enumerate(lanes):
        cy = top + lane_h * i + lane_h / 2
        out.append(f'<line class="lane" x1="{left}" x2="{W - right}" y1="{cy}" y2="{cy}"/>'
                   f'<text class="lane-lbl" x="{left - 12}" y="{cy + 4}" text-anchor="end">{esc(_tl(t))}</text>')
        for day, d in sorted((p for p in pts if p[1].obligation == t), key=lambda p: (p[0], p[1].id)):
            if day > hi:
                continue
            rad = 4 if len(d.dates) > 1 else 7
            tip = f"{day.isoformat()} | {d.id} {_tl(d.obligation)} | {d.party or 'party not stated'} | {d.text}"
            out.append(f'<a href="#dl-{d.id}"><circle class="dot t-{t}{" chk" if d.status == "conflict" else ""}" '
                       f'cx="{x(day):.1f}" cy="{cy}" r="{rad}" data-t="{esc(tip)}"/></a>')
    out.append("</svg>")
    return "".join(out)


# ---- anchor graph -------------------------------------------------------------------------------

def graph_svg(r: Result) -> str:
    A = r.anchors.anchors
    nodes = dict.fromkeys(A)
    for k in r.anchors.missing:
        nodes.setdefault(k)
    if not nodes:
        return '<p class="note">No anchor dates were defined in this document.</p>'
    uses: Counter = Counter()
    for d in r.deadlines:
        if d.anchor:
            key = norm_key(d.anchor)
            hit = next((k for k in sorted(nodes, key=len, reverse=True) if key.startswith(k)), None)
            if hit is None and d.anchor == "Expiration Date":
                hit = "expiration date"
            if hit is None and ("expiration" in key or "expiry" in key) and "expiration date" in nodes:
                hit = "expiration date"
            if hit:
                uses[hit] += 1
    in_cycle = {k for cyc in r.anchors.cycles for k in cyc}
    depth: dict[str, int] = {}

    def dep(k: str, seen: frozenset = frozenset()) -> int:
        if k in depth:
            return depth[k]
        a = A.get(k)
        if a is None or not a.base or k in in_cycle or k in seen:
            depth[k] = 0 if k not in in_cycle else -1
            return max(depth[k], 0)
        depth[k] = dep(a.base, seen | {k}) + 1
        return depth[k]

    for k in nodes:
        dep(k)
    max_d = max([v for v in depth.values()] + [0])
    for k in in_cycle:
        depth[k] = max_d + 1
    cols: dict[int, list[str]] = defaultdict(list)
    for k in sorted(nodes, key=lambda k: (depth[k], k)):
        cols[depth[k]].append(k)
    bw, bh, gx, gy, pad = 210, 58, 70, 22, 20
    ncol = max(cols) + 1
    nrow = max(len(v) for v in cols.values())
    W = pad * 2 + ncol * bw + (ncol - 1) * gx + (90 if in_cycle else 0)
    H = pad * 2 + nrow * bh + (nrow - 1) * gy + 10
    pos = {k: (pad + c * (bw + gx), pad + i * (bh + gy)) for c, ks in cols.items() for i, k in enumerate(ks)}
    out = [f'<svg class="graph" viewBox="0 0 {W} {H}" style="max-width:{W}px" role="img" '
           'aria-label="Anchor dependency graph"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" '
           'markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="arrow"/>'
           "</marker></defs>"]
    loop_i = 0
    for k, a in A.items():
        if a.base and a.base in pos:
            x1, y1 = pos[a.base]
            x2, y2 = pos[k]
            cyc = k in in_cycle and a.base in in_cycle
            sx, sy, ex, ey = x1 + bw, y1 + bh / 2, x2, y2 + bh / 2
            if cyc and abs(x1 - x2) < 1:
                sx, ex = x1 + bw, x2 + bw
                mid = sx + 40 + 28 * loop_i
                loop_i += 1
                path = f"M{sx} {sy} C{mid} {sy} {mid} {ey} {ex + 2} {ey}"
            else:
                mx = (sx + ex) / 2
                path = f"M{sx} {sy} C{mx} {sy} {mx} {ey} {ex - 2} {ey}"
            out.append(f'<path class="edge{" bad" if cyc else ""}" d="{path}" marker-end="url(#arr)"/>')
    for k, (x0, y0) in pos.items():
        a = A.get(k)
        if a is None:
            cls, name, sub = "missing", k.title(), "never defined"
        else:
            cls = {"resolved": "ok", "cycle": "cyc", "conflict": "cyc"}.get(a.status, "missing")
            name = a.name
            sub = a.date.isoformat() if a.date else a.status
        tip = f"{name}: " + (" ".join(a.steps + a.issues) if a else "used but never defined")
        badge = f'<text class="badge" x="{x0 + bw - 12}" y="{y0 + 44}" text-anchor="end">{uses[k]} use{"s" if uses[k] != 1 else ""}</text>' if uses[k] else ""
        out.append(f'<g class="node {cls}" data-t="{esc(tip)}" tabindex="0"><rect x="{x0}" y="{y0}" width="{bw}" '
                   f'height="{bh}" rx="14"/><text class="nm" x="{x0 + 14}" y="{y0 + 24}">{esc(name[:24])}</text>'
                   f'<text class="sub num" x="{x0 + 14}" y="{y0 + 44}">{esc(sub)}</text>{badge}</g>')
    out.append("</svg>")
    return "".join(out)


# ---- clause view --------------------------------------------------------------------------------

def clause_html(r: Result) -> str:
    by_clause: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for d in r.deadlines:
        by_clause[d.clause_id].append((d.start, d.end, f'<a class="mk t-{d.obligation}" id="mk-{d.id}" href="#dl-{d.id}" data-t="{esc(d.id + ": " + (d.date or d.status))}">'))
    for a in r.anchors.anchors.values():
        by_clause[a.clause_id].append((a.start, a.end, f'<span class="anc" data-t="{esc(a.name + ": " + (a.date.isoformat() if a.date else a.status))}">'))
    parts = []
    for c in r.clauses:
        spans = sorted(by_clause.get(c.id, []))
        out, pos = [], 0
        for s, e, tag in spans:
            if s < pos:
                continue
            out.append(esc(c.text[pos:s]))
            close = "</a>" if tag.startswith("<a") else "</span>"
            out.append(f"{tag}{esc(c.text[s:e])}{close}")
            pos = e
        out.append(esc(c.text[pos:]))
        head = f'<span class="lbl num">{esc(c.label)}</span>' if c.label else ""
        parts.append(f'<article class="clause" id="cl-{c.id}"><h3>{head}{esc(c.heading or "Untitled")}</h3>'
                     f'<p>{"".join(out)}</p></article>')
    return "".join(parts)


# ---- tables -------------------------------------------------------------------------------------

def _deadline_row(d: Deadline) -> str:
    dates = ""
    if len(d.dates) > 1:
        dates = (f'<details><summary>{len(d.dates)} dates</summary><div class="dates num">'
                 + " ".join(esc(x) for x in d.dates) + "</div></details>")
    steps = "".join(f"<li>{esc(s)}</li>" for s in d.steps)
    issues = "".join(f'<li class="bad-t">{esc(i)}</li>' for i in d.issues)
    return (f'<tr id="dl-{d.id}"><td class="num">{d.id}</td><td class="num">{esc(d.date or "none")}{dates}</td>'
            f'<td><span class="pill tp t-{d.obligation}">{esc(_tl(d.obligation))}</span>'
            f'<div class="note num">{d.confidence:.2f} {esc(d.type_source)}</div></td>'
            f"<td>{esc(d.party or 'not stated')}</td><td>{_status_pill(d.status)}<div class='note'>{esc(d.kind)}</div></td>"
            f'<td><a href="#mk-{d.id}">{esc(d.clause_title)}</a><div class="quote">{esc(d.text)}</div>'
            f'<details><summary>How it was computed</summary><ol class="steps">{steps}{issues}</ol></details></td></tr>')


def render(r: Result) -> str:
    dated = [d for d in r.deadlines if d.dates and d.status in ("resolved", "conflict")]
    review = r.review()
    upcoming = []
    for d in dated:
        later = [x for x in d.dates if not r.as_of or x >= r.as_of.isoformat()]
        if later:
            upcoming.append((later[0], d))
    upcoming = sorted(upcoming, key=lambda p: (p[0], p[1].id))[:10]
    events = [d for d in r.deadlines if d.status == "event"]
    n_dates = sum(len(d.dates) for d in dated)
    tiles = (
        f'<div class="tiles"><div class="card lift tile solid"><span class="lbl">Deadlines found</span><span class="big num">{len(r.deadlines)}</span><span class="note">{len(dated)} dated, {len(events)} event-based, {sum(d.status == "unresolved" for d in r.deadlines)} unresolved</span></div>'
        f'<div class="card lift tile"><span class="lbl">Calendar entries</span><span class="big num">{n_dates}</span><span class="pill flat">to {esc(str(r.horizon_end or "n/a"))}</span></div>'
        f'<div class="card lift tile"><span class="lbl">Anchors resolved</span><span class="big num">{sum(a.status == "resolved" for a in r.anchors.anchors.values())}<small>/{len(r.anchors.anchors) + len(r.anchors.missing)}</small></span><span class="pill {"good" if not r.anchors.missing and not r.anchors.cycles else "warn"}">{len(r.anchors.missing)} missing, {len(r.anchors.cycles)} cycle{"" if len(r.anchors.cycles) == 1 else "s"}</span></div>'
        f'<div class="card lift tile"><span class="lbl">Needs review</span><span class="big num">{len(review)}</span><span class="pill {"bad" if review else "good"}">{"check before relying" if review else "nothing flagged"}</span></div></div>')
    legend = "".join(f'<span><i class="sw t-{t}"></i>{esc(_tl(t))}</span>' for t in TYPE_ORDER if any(d.obligation == t for d in dated))
    nxt = "".join(f'<li><span class="num">{esc(x)}</span> <a href="#dl-{d.id}">{esc(d.id)}</a> <span class="pill tp t-{d.obligation}">{esc(_tl(d.obligation))}</span> {esc(_brief(d.sentence))}</li>' for x, d in upcoming)
    overview = (f'<div class="head"><div><h1>{esc(r.source)}</h1><p class="sub">Key dates and obligations pulled from the contract text. '
                f'Every date links to the clause it came from and to the steps that produced it.</p></div><span class="tag">as of {esc(str(r.as_of or "n/a"))}</span></div>'
                f'{tiles}<section class="card panel-card"><div class="row-head"><h2>Timeline {_info("tl")}</h2><div class="legend">{legend}</div></div>'
                f'<div class="scroll">{timeline_svg(r)}</div><p class="hint">Big dots are one-off deadlines, small dots are recurring ones. Hover or tap a dot; click to open its row.</p></section>'
                f'<section class="card panel-card solid-read"><h2>Next up <span class="note">(next date of each deadline)</span></h2><ol class="next">{nxt or "<li>No upcoming dated deadlines.</li>"}</ol></section>')
    rows = "".join(_deadline_row(d) for d in r.deadlines)
    deadlines = (f'<div class="head"><div><h1>Deadlines</h1><p class="sub">One row per obligation. Recurring rows list every date in the window. '
                 f'Type confidence comes from the rule or the naive Bayes classifier.</p></div><span class="tag">{len(r.deadlines)} rows</span></div>'
                 f'<section class="card panel-card solid-read"><div class="scroll"><table class="dl"><thead><tr><th>ID</th><th>Date</th><th>Type {_info("type")}</th><th>Who acts</th><th>Status {_info("status")}</th><th>Source</th></tr></thead><tbody>{rows}</tbody></table></div></section>')
    arows = "".join(f'<tr><td>{esc(a.name)}</td><td class="num">{esc(a.date.isoformat() if a.date else "none")}</td><td>{esc(a.kind)}</td><td>{esc(r.anchors.anchors[a.base].name if a.base in r.anchors.anchors else (a.base or "stated"))}</td><td>{_status_pill(a.status)}</td></tr>' for a in r.anchors.anchors.values())
    arows += "".join(f'<tr><td>{esc(k.title())}</td><td class="num">none</td><td>undefined</td><td>used in {esc(", ".join(v))}</td><td>{_status_pill("unresolved")}</td></tr>' for k, v in sorted(r.anchors.missing.items()))
    anchors = (f'<div class="head"><div><h1>Anchor graph</h1><p class="sub">Arrows run from an anchor to the dates defined from it. '
               f'Red marks a circular definition; dashed boxes are anchors the contract uses but never defines.</p></div></div>'
               f'<section class="card panel-card"><div class="scroll">{graph_svg(r)}</div></section>'
               f'<section class="card panel-card solid-read"><h2>Anchors</h2><div class="scroll"><table><thead><tr><th>Name</th><th>Date</th><th>Kind</th><th>Depends on</th><th>Status</th></tr></thead><tbody>{arows}</tbody></table></div></section>')
    clauses = (f'<div class="head"><div><h1>Clauses</h1><p class="sub">Highlighted spans are what the extractor read. Colored marks are deadlines (click for the row); '
               f'underlined spans define anchors.</p></div></div><section class="card panel-card solid-read cl">{clause_html(r)}</section>')
    rv = "".join(f'<li class="card rv"><span class="pill {"bad" if x["what"] in ("conflict", "cycle") else "warn" if x["what"] != "note" else "flat"}">{esc(x["what"])}</span> '
                 f'{("<a href=" + chr(34) + "#dl-" + x["deadline"] + chr(34) + ">" + esc(x["deadline"]) + "</a> ") if x["deadline"] else ""}'
                 f'<b>{esc(x["text"])}</b> <span class="note">{esc(x["where"])}</span><div>{esc(x["why"])}</div></li>' for x in review)
    ev = "".join(f'<li><a href="#dl-{d.id}">{d.id}</a> {esc(d.party or "")}: {esc(d.text)} <span class="note">(after {esc(d.anchor or "an event")})</span></li>' for d in events)
    review_html = (f'<div class="head"><div><h1>Unresolved and needs review</h1><p class="sub">Anything here could make a calendar wrong. '
                   f'Fix it by reading the clause, then confirm against the signed contract.</p></div></div>'
                   f'<ul class="rvl">{rv or "<li class=card>Nothing flagged.</li>"}</ul>'
                   f'<section class="card panel-card solid-read"><h2>Rules tied to events {_info("event")}</h2><ul class="steps">{ev or "<li>None.</li>"}</ul></section>')
    views = {"overview": overview, "deadlines": deadlines, "anchors": anchors, "clauses": clauses, "review": review_html}
    body = "".join(f'<section class="view" data-view="{k}" hidden>{v}</section>' for k, v in views.items())
    dock = "".join(f'<button type="button" data-view="{k}">{k.title()}</button>' for k in views)
    return (PAGE.replace("%TITLE%", esc(f"Contract Dates: {r.source}")).replace("%SOURCE%", esc(r.source))
            .replace("%BODY%", body).replace("%DOCK%", dock).replace("%REVIEW%", str(len(review))))


def _info(key: str) -> str:
    return f'<span class="i" data-tip="{key}" tabindex="0" aria-label="What does this mean?">?</span>'


def _brief(s: str, n: int = 90) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 3] + "..."


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%TITLE%</title>
<style>
:root {
  --wall: #cdb9a3; --wall-2: #e9ddcf; --wood: #6b4a33; --wood-2: #8a6447; --floor: #b89a80; --glow: #fff6e6; --leaf: #6f7f52; --sofa-1: #4a3a30; --sofa-2: #2c221c; --paper: #fbf6ef;
  --ink: #2a2019; --ink-2: rgba(42, 32, 25, .66); --ink-3: rgba(42, 32, 25, .4);
  --glass: rgba(255, 250, 244, .20); --glass-edge: rgba(255, 255, 255, .55); --card: rgba(255, 252, 248, .52); --card-hi: rgba(255, 255, 255, .78); --solidcard: rgba(255, 252, 248, .86);
  --shadow: rgba(70, 40, 20, .22);
  --me: #e2583a; --good: #1f9a72; --good-bg: rgba(31, 154, 114, .14); --bad: #c8452c; --bad-bg: rgba(226, 88, 58, .14); --warn: #a8670f; --warn-bg: rgba(200, 130, 20, .15);
  --solid: #2a2019; --solid-fg: #fbf5ee;
  --t-payment: #e2583a; --t-notice: #3b6fb6; --t-insurance: #1f9a72; --t-reporting: #8a5cc7; --t-delivery: #c98a12; --t-renewal: #0f8a9a; --t-termination: #b2324b; --t-confidentiality_survival: #6b4a33; --t-other: #7d7468;
  --f-ui: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif; --f-num: "Cascadia Mono", ui-monospace, "SF Mono", Consolas, monospace;
  --r-lg: 28px; --r-md: 18px; --r-pill: 999px;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24; --paper: #3a2d24;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .68); --ink-3: rgba(246, 236, 226, .4);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --solid: #f6ece2; --solid-fg: #2a2019;
  --t-payment: #ff7a55; --t-notice: #7fa8e8; --t-insurance: #4fd1a1; --t-reporting: #b893f0; --t-delivery: #f0b45a; --t-renewal: #4cc7d6; --t-termination: #ff7b93; --t-confidentiality_survival: #d2a47e; --t-other: #b9ada0; color-scheme: dark } }
:root[data-theme="dark"] {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24; --paper: #3a2d24;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .68); --ink-3: rgba(246, 236, 226, .4);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --solid: #f6ece2; --solid-fg: #2a2019;
  --t-payment: #ff7a55; --t-notice: #7fa8e8; --t-insurance: #4fd1a1; --t-reporting: #b893f0; --t-delivery: #f0b45a; --t-renewal: #4cc7d6; --t-termination: #ff7b93; --t-confidentiality_survival: #d2a47e; --t-other: #b9ada0; color-scheme: dark }
* { box-sizing: border-box }
html, body { min-height: 100%; margin: 0 }
body { background: var(--wall); color: var(--ink); font-family: var(--f-ui); font-size: 14px; line-height: 1.5; -webkit-font-smoothing: antialiased }
a { color: inherit }
.num { font-family: var(--f-num); font-variant-numeric: tabular-nums; letter-spacing: -.02em }
.room { position: fixed; inset: 0; z-index: 0; overflow: hidden; background: radial-gradient(60% 50% at 78% 18%, var(--glow), transparent 70%), linear-gradient(180deg, var(--wall-2) 0%, var(--wall) 62%, var(--floor) 62.2%, var(--floor) 100%) }
.room i { position: absolute; display: block }
.room .panel { left: 0; top: 0; width: 13%; height: 70%; background: repeating-linear-gradient(90deg, var(--wood) 0 18px, var(--wood-2) 18px 22px) }
.room .shelf { right: 6%; top: 8%; width: 30%; height: 46%; border-radius: 6px; background: linear-gradient(180deg, var(--wood-2), var(--wood)); box-shadow: inset 0 -14px 0 rgba(0,0,0,.18) }
.room .cal { right: 11%; top: 12%; width: 20%; height: 32%; border-radius: 6px; background: linear-gradient(var(--me) 0 18%, transparent 18%), repeating-linear-gradient(90deg, transparent 0 calc(14.28% - 2px), rgba(0,0,0,.12) calc(14.28% - 2px) 14.28%), repeating-linear-gradient(180deg, transparent 0 calc(16.4% - 2px), rgba(0,0,0,.12) calc(16.4% - 2px) 16.4%), var(--paper); box-shadow: 0 10px 24px -10px var(--shadow) }
.room .cal::after { content: ""; position: absolute; left: 44%; top: 50%; width: 12%; height: 14%; border: 3px solid var(--me); border-radius: 50% }
.room .sofa { left: -4%; bottom: 8%; width: 34%; height: 22%; border-radius: 40px 40px 12px 12px; background: linear-gradient(180deg, var(--sofa-1), var(--sofa-2)) }
.room .lamp { left: 26%; top: 18%; width: 160px; height: 160px; border-radius: 50%; background: radial-gradient(circle, var(--glow) 0%, transparent 65%) }
.room .plant { right: 2%; bottom: 14%; width: 120px; height: 240px; border-radius: 60px 60px 20px 20px; background: radial-gradient(ellipse at 50% 30%, var(--leaf), transparent 70%) }
.room .table { left: 40%; bottom: 4%; width: 26%; height: 9%; border-radius: 50%; background: radial-gradient(ellipse, var(--wood-2), var(--wood) 70%, transparent 72%) }
.glass { background: var(--glass); -webkit-backdrop-filter: blur(26px) saturate(150%); backdrop-filter: blur(26px) saturate(150%); border: 1px solid var(--glass-edge); box-shadow: inset 0 1px 0 var(--glass-edge), 0 24px 60px -20px var(--shadow) }
.card { background: var(--card); border: 1px solid var(--glass-edge); border-radius: var(--r-md); box-shadow: inset 0 1px 0 var(--glass-edge); transition: transform .25s cubic-bezier(.2,.8,.2,1), background .25s }
.card.lift:hover { transform: translateY(-4px); background: var(--card-hi) }
.card.solid-read { background: var(--solidcard) }
.app { position: relative; z-index: 1; max-width: 1180px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; padding: 18px 16px 110px }
.bar { display: flex; align-items: center; gap: 12px; padding: 7px 8px; border-radius: var(--r-pill) }
.who { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 13px; white-space: nowrap }
.who b { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; background: var(--solid); color: var(--solid-fg); font-size: 11px }
.mid { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; max-width: 460px; margin: 0 auto; padding: 7px 14px; border-radius: var(--r-pill); background: var(--card); font-size: 13px; color: var(--ink-2); overflow: hidden; white-space: nowrap; text-overflow: ellipsis }
.mid .orb { flex: none; width: 14px; height: 14px; border-radius: 50%; background: radial-gradient(circle at 35% 35%, #fff, var(--me) 55%, #3f6532) }
.chip { font-size: 12px; padding: 6px 12px; border-radius: var(--r-pill); background: var(--card); white-space: nowrap; color: var(--ink-2) }
.stage { border-radius: var(--r-lg); padding: clamp(16px, 3vw, 30px); min-height: 60vh }
.head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 12px; margin-bottom: 18px }
h1 { margin: 0; font-size: clamp(22px, 3.2vw, 30px); font-weight: 600; letter-spacing: -.02em; overflow-wrap: anywhere }
.sub { margin: 4px 0 0; color: var(--ink-2); max-width: 70ch }
.tag { font-family: var(--f-num); font-size: 11px; padding: 7px 12px; border-radius: var(--r-pill); background: var(--solid); color: var(--solid-fg); white-space: nowrap }
.view:not([hidden]) { animation: unfrost .45s cubic-bezier(.2,.8,.2,1) both; display: flex; flex-direction: column; gap: 14px }
@keyframes unfrost { from { filter: blur(14px); opacity: .25; transform: scale(.985) } to { filter: none; opacity: 1; transform: none } }
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px }
.tile { padding: 16px 18px; display: flex; flex-direction: column; gap: 6px; min-width: 0 }
.tile .lbl { font-size: 12px; color: var(--ink-2) }
.tile .big { font-size: 30px; font-weight: 500 }
.tile .big small { font-size: 16px; opacity: .5 }
.tile.solid { background: var(--solid); color: var(--solid-fg); border-color: transparent }
.tile.solid .lbl, .tile.solid .note { color: inherit; opacity: .75 }
.note { font-size: 12px; color: var(--ink-2) }
.pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: var(--r-pill); width: fit-content; white-space: nowrap }
.pill.good { background: var(--good-bg); color: var(--good) } .pill.bad { background: var(--bad-bg); color: var(--bad) } .pill.warn { background: var(--warn-bg); color: var(--warn) } .pill.flat { background: var(--card); color: var(--ink-2) }
.pill.tp { color: #fff; background: var(--c) }
.panel-card { padding: 18px 20px; min-width: 0 }
.panel-card h2 { margin: 0 0 8px; font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 6px }
.row-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 10px }
.row-head h2 { margin: 0 }
.legend { display: flex; gap: 12px; font-size: 12px; color: var(--ink-2); flex-wrap: wrap }
.legend span { display: inline-flex; align-items: center; gap: 6px }
.legend .sw { width: 10px; height: 10px; border-radius: 50%; background: var(--c) }
.t-payment { --c: var(--t-payment) } .t-notice { --c: var(--t-notice) } .t-insurance { --c: var(--t-insurance) } .t-reporting { --c: var(--t-reporting) } .t-delivery { --c: var(--t-delivery) } .t-renewal { --c: var(--t-renewal) } .t-termination { --c: var(--t-termination) } .t-confidentiality_survival { --c: var(--t-confidentiality_survival) } .t-other { --c: var(--t-other) }
svg text { fill: var(--ink); font-family: var(--f-ui) }
.tl { width: 100%; min-width: 760px; height: auto; display: block }
.tl .grid { stroke: var(--ink-3); stroke-dasharray: 2 4; opacity: .6 } .tl .axis { font-size: 11px; fill: var(--ink-2); font-family: var(--f-num) }
.tl .lane { stroke: var(--ink-3); opacity: .35 } .tl .lane-lbl { font-size: 12px; fill: var(--ink-2) }
.tl .anc-line { stroke: var(--me); stroke-width: 1.5; stroke-dasharray: 5 4; opacity: .8 } .tl .anc-lbl { font-size: 11px; fill: var(--me); font-weight: 600 }
.tl .dot { fill: var(--c); stroke: var(--card-hi); stroke-width: 1.5; cursor: pointer; transition: r .15s }
.tl .dot:hover { stroke: var(--ink); stroke-width: 2 } .tl .dot.chk { stroke: var(--bad); stroke-width: 3 }
.graph { width: 100%; height: auto; display: block }
.graph .edge { fill: none; stroke: var(--ink-2); stroke-width: 1.6 } .graph .edge.bad { stroke: var(--bad); stroke-width: 2.2 } .graph .arrow { fill: var(--ink-2) }
.graph .node rect { fill: var(--card-hi); stroke: var(--glass-edge); stroke-width: 1.2 } .graph .node.ok rect { stroke: var(--good) }
.graph .node.cyc rect { fill: var(--bad-bg); stroke: var(--bad); stroke-width: 2 } .graph .node.missing rect { fill: var(--warn-bg); stroke: var(--warn); stroke-dasharray: 6 4; stroke-width: 1.6 }
.graph .nm { font-size: 13px; font-weight: 600 } .graph .sub { font-size: 12px; fill: var(--ink-2) } .graph .badge { font-size: 11px; fill: var(--me); font-weight: 600 }
.graph .node { cursor: help } .graph .node:focus-visible rect { stroke: var(--me); stroke-width: 3 }
table { width: 100%; border-collapse: collapse; font-size: 13px }
th { text-align: left; font-weight: 500; color: var(--ink-2); font-size: 12px; padding: 0 10px 10px; white-space: nowrap }
td { padding: 10px; border-top: 1px solid var(--glass-edge); vertical-align: top }
tbody tr:hover td { background: var(--card) }
tr.flash td { animation: flash 1.6s ease-out } .flash { animation: flash 1.6s ease-out }
@keyframes flash { 0%, 30% { background: var(--warn-bg); box-shadow: 0 0 0 3px var(--warn-bg) } 100% { background: transparent } }
.scroll { overflow-x: auto } .scroll table { min-width: 720px }
.quote { color: var(--ink-2); font-size: 12.5px; margin-top: 3px }
details summary { cursor: pointer; color: var(--me); font-size: 12px; margin-top: 4px }
.dates { font-size: 11.5px; line-height: 1.7; max-width: 340px; color: var(--ink-2) }
.steps { margin: 6px 0 0; padding-left: 20px; display: flex; flex-direction: column; gap: 4px; max-width: 80ch; font-size: 12.5px }
.bad-t { color: var(--bad) }
.next { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 6px }
.cl { display: flex; flex-direction: column; gap: 14px }
.clause h3 { margin: 0 0 4px; font-size: 14px; font-weight: 600 } .clause h3 .lbl { color: var(--me); margin-right: 8px }
.clause p { margin: 0; max-width: 92ch; line-height: 1.75 }
.mk { text-decoration: none; padding: 1px 3px; border-radius: 5px; background: color-mix(in srgb, var(--c) 22%, transparent); box-shadow: inset 0 -2px 0 var(--c) }
.mk:hover, .mk:focus-visible { background: color-mix(in srgb, var(--c) 38%, transparent) }
.anc { text-decoration: underline dashed var(--me) 1.5px; text-underline-offset: 3px }
.rvl { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px }
.rv { padding: 12px 16px; display: block }
.hint { font-size: 11.5px; color: var(--ink-3); margin: 10px 0 0 }
[data-tip], [data-t] { cursor: help }
.i { flex: none; display: inline-grid; place-items: center; width: 15px; height: 15px; border-radius: 50%; font-size: 10px; font-weight: 700; border: 1px solid currentColor; opacity: .7 }
.tip { position: fixed; z-index: 30; left: 0; top: 0; max-width: min(340px, calc(100vw - 24px)); padding: 11px 13px; border-radius: 14px; background: var(--solid); color: var(--solid-fg); font-size: 12.5px; line-height: 1.5; box-shadow: 0 14px 34px -10px var(--shadow); pointer-events: none; opacity: 0; transform: translateY(4px); transition: opacity .15s, transform .15s }
.tip.on { opacity: 1; transform: none } .tip .t { display: block; font-weight: 600; margin-bottom: 3px }
.dock { position: fixed; z-index: 5; left: 50%; transform: translateX(-50%); bottom: 16px; display: flex; gap: 4px; padding: 6px; border-radius: var(--r-pill); max-width: calc(100vw - 24px); overflow-x: auto }
.dock button { font: inherit; font-size: 13px; font-weight: 500; color: var(--ink-2); background: transparent; border: 0; padding: 9px 15px; border-radius: var(--r-pill); cursor: pointer; white-space: nowrap }
.dock button:hover { color: var(--ink) }
.dock button[aria-current="page"] { background: var(--card-hi); color: var(--ink); box-shadow: 0 4px 14px -6px var(--shadow) }
button:focus-visible, [tabindex]:focus-visible, a:focus-visible { outline: 2px solid var(--me); outline-offset: 2px }
.foot { font-size: 11.5px; color: var(--ink-2); text-align: center; padding: 6px 14px; margin: 0 auto; border-radius: var(--r-pill); background: var(--card-hi); width: fit-content; max-width: 100% }
@media (prefers-reduced-motion: reduce) { .view:not([hidden]) { animation: none } .card, .tip { transition: none } .flash, tr.flash td { animation: none } }
@media (max-width: 860px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)) } .bar .chip { display: none } }
@media (max-width: 520px) { .who span { display: none } .tile .big { font-size: 24px } .dock button { padding: 9px 10px; font-size: 12.5px } }
</style></head><body>
<div class="room" aria-hidden="true"><i class="panel"></i><i class="shelf"></i><i class="cal"></i><i class="lamp"></i><i class="sofa"></i><i class="plant"></i><i class="table"></i></div>
<div class="app">
  <header class="bar glass"><div class="who" data-tip="who" tabindex="0"><b>CD</b><span>contract-dates</span></div>
    <div class="mid"><span class="orb" aria-hidden="true"></span>%SOURCE%</div><span class="chip" data-tip="data" tabindex="0">%REVIEW% to review</span></header>
  <main class="stage glass" id="stage">%BODY%</main>
  <p class="foot">Generated by contract-dates. Rule-based extraction from the document text: verify every date against the signed contract. Not legal advice.</p>
</div>
<nav class="dock glass" aria-label="Views">%DOCK%</nav>
<div class="tip" id="tip" role="tooltip"></div>
<script>
const TIPS = {
  who: '<span class="t">contract-dates</span>Reads a contract and lists what is due when. Every date shows the steps that produced it.',
  data: '<span class="t">Needs review</span>Number conflicts, undefined anchors, circular definitions and other notes. See the Review tab.',
  tl: '<span class="t">Timeline</span>One lane per obligation type. Dashed lines are anchor dates such as the Effective Date.',
  type: '<span class="t">Obligation type</span>Strong keyword rules first (auto-renewal, insurance, survival, net N), otherwise a small naive Bayes classifier. The number is its confidence.',
  status: '<span class="t">Status</span>resolved: a calendar date. event: counted from something that has no date yet (an invoice, a request). conflict: words and figures disagree. unresolved: the anchor is missing or circular.',
  event: '<span class="t">Event rules</span>These run from an event with no fixed date, such as receipt of an invoice. They cannot go on a calendar until the event happens.'
};
const stage = document.getElementById("stage"), tip = document.getElementById("tip");
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const views = [...document.querySelectorAll(".view")];
function show(name, target) {
  hideTip();
  const v = views.find(x => x.dataset.view === name) ? name : "overview";
  views.forEach(x => x.hidden = x.dataset.view !== v);
  document.querySelectorAll(".dock button").forEach(b => b.dataset.view === v ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (target) { target.scrollIntoView({block: "center"}); target.classList.remove("flash"); void target.offsetWidth; target.classList.add("flash") }
  else scrollTo({top: 0});
}
function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  const el = h && !views.some(v => v.dataset.view === h) ? document.getElementById(h) : null;
  if (el) { const sec = el.closest(".view"); show(sec.dataset.view, el) } else show(h || "overview");
}
document.querySelectorAll(".dock button").forEach(b => b.addEventListener("click", () => { history.replaceState(null, "", "#" + b.dataset.view); show(b.dataset.view) }));
addEventListener("hashchange", route);
const SEL = "[data-tip],[data-t]";
let tipFor = null;
function showTip(el) {
  const h = el.dataset.tip ? TIPS[el.dataset.tip] : esc(el.dataset.t || "");
  if (!h) return hideTip();
  tipFor = el; tip.innerHTML = h; tip.classList.add("on");
  const r = el.getBoundingClientRect(), t = tip.getBoundingClientRect(), pad = 12;
  let left = Math.max(pad, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - pad));
  let top = r.top - t.height - 10; if (top < pad) top = Math.min(r.bottom + 10, innerHeight - t.height - pad);
  tip.style.left = left + "px"; tip.style.top = Math.max(pad, top) + "px";
}
function hideTip() { tipFor = null; tip.classList.remove("on") }
document.addEventListener("pointerover", e => { if (e.pointerType !== "mouse") return; const el = e.target.closest(SEL); if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip() });
document.addEventListener("focusin", e => { const el = e.target.closest(SEL); if (el) showTip(el) });
document.addEventListener("focusout", hideTip);
document.addEventListener("keydown", e => { if (e.key === "Escape") hideTip() });
addEventListener("scroll", hideTip, {passive: true});
route();
</script>
</body></html>
"""
