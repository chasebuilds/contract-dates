import csv
import io
import json
import re

from contract_dates import Settings, extract_text
from contract_dates.outputs import fold, ics_escape, to_csv, to_ics, to_json
from contract_dates.report import render
from contract_dates.synth import generate


def _result(kind="saas", seed=26):
    c = generate(kind, seed)
    return extract_text(c.text(), f"{kind}-{seed}.txt", Settings(date_order=c.date_order))


def unfold(ics: str) -> list[str]:
    return ics.replace("\r\n ", "").split("\r\n")


def test_ics_is_valid_rfc5545_shape():
    ics = to_ics(_result(), (14, 3))
    assert ics.endswith("\r\n")
    assert "\n" not in ics.replace("\r\n", "")  # every line break is CRLF
    for raw in ics.split("\r\n"):
        assert len(raw.encode("utf-8")) <= 75
    lines = [x for x in unfold(ics) if x]
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    assert "VERSION:2.0" in lines and any(x.startswith("PRODID:") for x in lines)
    stack = []
    for x in lines:
        if x.startswith("BEGIN:"):
            stack.append(x[6:])
        elif x.startswith("END:"):
            assert stack.pop() == x[4:]
    assert not stack
    events = ics.count("BEGIN:VEVENT")
    assert events > 5
    uids = [x for x in lines if x.startswith("UID:")]
    assert len(uids) == len(set(uids)) == events
    for block in re.findall(r"BEGIN:VEVENT\r\n(.*?)END:VEVENT", ics.replace("\r\n ", ""), re.S):
        for prop in ("UID:", "DTSTAMP:", "DTSTART;VALUE=DATE:", "DTEND;VALUE=DATE:", "SUMMARY:"):
            assert prop in block
    assert "TRIGGER:-P14D" in ics and "TRIGGER:-P3D" in ics and "ACTION:DISPLAY" in ics


def test_conflicts_are_marked_and_unresolved_left_out():
    r = _result()
    ics = unfold(to_ics(r))
    assert any(x.startswith("SUMMARY:CHECK ") for x in ics)
    unresolved = [d for d in r.deadlines if d.status == "unresolved"]
    assert unresolved and not any(d.id in x for d in unresolved for x in ics if x.startswith("UID:"))


def test_fold_and_escape():
    long = "DESCRIPTION:" + "é" * 80
    folded = fold(long)
    parts = folded.split("\r\n")
    assert all(len(p.encode("utf-8")) <= 75 for p in parts)
    assert all(p.startswith(" ") for p in parts[1:])
    assert folded.replace("\r\n ", "") == long
    assert ics_escape("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"


def test_ics_deterministic():
    assert to_ics(_result()) == to_ics(_result())


def test_csv_and_json():
    r = _result()
    rows = list(csv.DictReader(io.StringIO(to_csv(r))))
    assert len(rows) == len(r.deadlines) and rows[0]["id"] == "d01"
    data = json.loads(to_json(r))
    assert {"deadlines", "anchors", "cycles", "missing_anchors", "review"} <= set(data)
    assert data["cycles"]


def test_html_report_is_self_contained():
    html = render(_result())
    for view in ("overview", "deadlines", "anchors", "clauses", "review"):
        assert f'data-view="{view}"' in html
    assert html.count("<svg") >= 2 and 'class="mk ' in html and 'id="dl-d01"' in html
    assert "backdrop-filter" in html
    assert not re.search(r"""(?:src|href)=["']https?://""", html)
    assert "@import" not in html
