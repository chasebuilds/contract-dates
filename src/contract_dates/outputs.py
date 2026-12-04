"""Deadlines table (CSV / JSON) and an RFC 5545 calendar with VALARM reminders."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, timedelta

from .extract import Result

CSV_FIELDS = ["id", "date", "dates", "kind", "status", "obligation", "confidence", "party", "anchor", "clause",
              "text", "issues"]


def to_json(result: Result) -> str:
    return json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n"


def to_csv(result: Result) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    w.writeheader()
    for d in result.deadlines:
        w.writerow({"id": d.id, "date": d.date or "", "dates": " ".join(d.dates), "kind": d.kind, "status": d.status,
                    "obligation": d.obligation, "confidence": f"{d.confidence:.2f}", "party": d.party or "",
                    "anchor": d.anchor or "", "clause": d.clause_title, "text": d.text, "issues": "; ".join(d.issues)})
    return buf.getvalue()


# ---- ICS ----------------------------------------------------------------------------------------

def ics_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def fold(line: str) -> str:
    """RFC 5545 3.1: lines over 75 octets continue on the next line after CRLF + one space.
    Splits on UTF-8 octets without cutting a multi-byte character."""
    out, cur, size, limit = [], [], 0, 75
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > limit:
            out.append("".join(cur))
            cur, size, limit = [" "], 1, 75
        cur.append(ch)
        size += n
    out.append("".join(cur))
    return "\r\n".join(out)


def _uid(source: str, did: str, day: str) -> str:
    h = hashlib.sha1(f"{source}|{did}|{day}".encode()).hexdigest()[:16]
    return f"{h}-{did}-{day.replace('-', '')}@contract-dates.example.com"


def to_ics(result: Result, remind_days: tuple[int, ...] = (14, 3), include_anchors: bool = True) -> str:
    """One all-day VEVENT per deadline date. DTSTAMP comes from the as-of date so output is reproducible."""
    stamp = (result.as_of or date(2000, 1, 1)).strftime("%Y%m%dT000000Z")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//chasebuilds//contract-dates//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{ics_escape('Deadlines: ' + result.source)}"]

    def event(uid: str, day: str, summary: str, desc: str, alarms: bool) -> None:
        d = date.fromisoformat(day)
        lines.extend(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}", f"SUMMARY:{ics_escape(summary)}",
                      f"DESCRIPTION:{ics_escape(desc)}", "TRANSP:TRANSPARENT"])
        if alarms:
            for n in sorted(set(remind_days), reverse=True):
                lines.extend(["BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:-P{n}D",
                              f"DESCRIPTION:{ics_escape(f'In {n} days: {summary}')}", "END:VALARM"])
        lines.append("END:VEVENT")

    for dl in result.deadlines:
        if dl.status not in ("resolved", "conflict"):
            continue
        who = f"{dl.party}: " if dl.party else ""
        flag = "CHECK " if dl.status == "conflict" else ""
        summary = f"{flag}[{dl.obligation}] {who}{_brief(dl.sentence)}"
        desc = "\n".join([dl.sentence, "", f"Clause: {dl.clause_title}", "How it was computed:",
                          *[f"- {s}" for s in dl.steps], *[f"! {i}" for i in dl.issues],
                          "", "Verify against the signed contract. Not legal advice."])
        for day in dl.dates:
            event(_uid(result.source, dl.id, day), day, summary, desc, True)
    if include_anchors:
        for a in result.anchors.anchors.values():
            if a.date and a.status == "resolved":
                event(_uid(result.source, a.key, a.date.isoformat()), a.date.isoformat(), f"Key date: {a.name}",
                      "\n".join(a.steps), a.key == "expiration date")
    lines.append("END:VCALENDAR")
    return "".join(fold(x) + "\r\n" for x in lines)


def _brief(sentence: str, n: int = 70) -> str:
    s = re.sub(r"\s+", " ", sentence).strip().rstrip(".")
    return s if len(s) <= n else s[: n - 3].rstrip() + "..."
