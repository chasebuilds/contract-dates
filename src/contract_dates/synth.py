"""Synthetic contracts with ground truth: commercial lease, SaaS subscription, vendor services, NDA,
equipment rental. All parties are fictional ("Example Holdings LLC") and contacts use example.com.

Each contract records, for every deadline it plants, the exact phrase, the expected dates, the
obligation type, the acting party and any trap. Expected dates are computed here with separate,
simpler arithmetic (the same written rules, not the extractor's code); business days use the
package's holiday calendar, which has its own tests against published dates.

Wording variants: every obligation sentence has four wordings. split="train" uses wordings 0 and 3,
split="test" uses 1 and 2, so the classifier is evaluated on sentence shapes it never saw.
"""

from __future__ import annotations

import calendar
import json
import random
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from .holidays import BusinessCalendar
from .numbers import int_to_ordinal_word, int_to_words, ordinal_suffix

KINDS = ("lease", "saas", "vendor", "nda", "equipment")
TITLES = {"lease": "COMMERCIAL LEASE", "saas": "SUBSCRIPTION AGREEMENT", "vendor": "SERVICES AGREEMENT",
          "nda": "MUTUAL NONDISCLOSURE AGREEMENT", "equipment": "EQUIPMENT RENTAL AGREEMENT"}
COMPANIES = ["Example Holdings LLC", "Sample Bakery Inc.", "Demo Logistics LLC", "Example Cloud Services Inc.",
             "Sample Analytics Corp.", "Demo Equipment Rentals LLC", "Example Widgets Inc.", "Sample Studio LLC",
             "Demo Freight Co.", "Example Clinic Partners LLC", "Sample Robotics Inc.", "Demo Coffee Roasters LLC"]
MONTH_NAMES = [calendar.month_name[i] for i in range(13)]


@dataclass
class Gold:
    phrase: str
    sentence: str
    kind: str
    status: str  # resolved | conflict | unresolved | event
    dates: list[str]
    type: str
    party: str | None
    trap: str | None = None


@dataclass
class Contract:
    kind: str
    seed: int
    date_order: str
    title: str
    paragraphs: list[str]
    gold: list[Gold]
    anchors: dict[str, str | None]
    traps: list[str]
    split: str
    numbered: list[bool] = field(default_factory=list)

    def text(self) -> str:
        return "\n\n".join([self.title, *self.paragraphs]) + "\n"

    def markdown(self) -> str:
        return "\n\n".join([f"# {self.title.title()}", *self.paragraphs]) + "\n"

    def truth(self) -> dict:
        d = asdict(self)
        d.pop("paragraphs")
        d.pop("numbered")
        return d


# ---- independent date helpers -------------------------------------------------------------------

def _months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


class _G:
    """Per-contract generation state: style choices, traps, the calendar window and the gold list."""

    def __init__(self, rng: random.Random, split: str, kind: str):
        self.rng, self.split, self.kind = rng, split, kind
        self.cal = BusinessCalendar()
        self.order = "EU" if rng.random() < 0.2 else "US"
        self.num_style = rng.choice(["digits", "both", "both", "words"])
        self.date_style = rng.choice(["long", "long", "ordinal", "dmy", "numeric", "iso"])
        self.conflict_left = 1 if rng.random() < 0.3 else 0
        self.roll = rng.random() < 0.3
        self.last_conflict = False
        self.gold: list[Gold] = []
        self.anchors: dict[str, str | None] = {}
        self.traps: list[str] = []
        self.paragraphs: list[str] = []
        self.eff = self._pick_effective()
        self.series_start = self.eff
        self.horizon = _months(self.eff, 36)

    def _pick_effective(self) -> date:
        r = self.rng.random()
        if r < 0.12:
            self.traps.append("feb29")
            return date(2028, 2, 29)
        y = self.rng.choice([2027, 2028, 2029])
        if r < 0.40:
            self.traps.append("holiday-window")
            m, lo, hi = self.rng.choice([(12, 17, 24), (11, 18, 26), (7, 1, 3), (1, 10, 16), (5, 20, 26)])
            return date(y, m, self.rng.randint(lo, hi))
        if r < 0.48:
            self.traps.append("month-end")
            return date(y, self.rng.choice([1, 3, 5, 8, 10]), 31)
        return date(y, 1, 1) + timedelta(days=self.rng.randrange(365))

    # formatting
    def num(self, n: int, conflict_ok: bool = True) -> str:
        self.last_conflict = False
        if conflict_ok and self.conflict_left:
            self.conflict_left -= 1
            self.last_conflict = True
            self.traps.append("number-conflict")
            wrong = n * 2 if n < 400 else n // 2
            return f"{int_to_words(n)} ({wrong})"
        style = self.num_style if self.rng.random() < 0.8 else self.rng.choice(["digits", "both", "words"])
        if style == "digits":
            return str(n)
        if style == "words":
            return int_to_words(n)
        return f"{int_to_words(n)} ({n})"

    def ordinal(self, n: int) -> str:
        style = self.num_style
        if style == "digits":
            return ordinal_suffix(n)
        if style == "words":
            return int_to_ordinal_word(n)
        return f"{int_to_ordinal_word(n)} ({ordinal_suffix(n)})"

    def d(self, x: date) -> str:
        s = self.date_style
        if s == "long":
            return f"{MONTH_NAMES[x.month]} {x.day}, {x.year}"
        if s == "ordinal":
            return f"the {ordinal_suffix(x.day)} day of {MONTH_NAMES[x.month]}, {x.year}"
        if s == "dmy":
            return f"{x.day} {MONTH_NAMES[x.month]} {x.year}"
        if s == "numeric":
            return f"{x.month:02d}/{x.day:02d}/{x.year}" if self.order == "US" else f"{x.day:02d}/{x.month:02d}/{x.year}"
        return x.isoformat()

    def wording(self, options: list[str]) -> str:
        idx = {"train": [0, 3], "test": [1, 2]}.get(self.split, [0, 1, 2, 3])
        return options[self.rng.choice(idx)]

    # date rules (independent of the extractor)
    def rollf(self, x: date) -> date:
        while self.roll and not self.cal.is_business_day(x):
            x += timedelta(days=1)
        return x

    def bdays(self, x: date, n: int) -> date:
        step, left = (1 if n > 0 else -1), abs(n)
        while left:
            x += timedelta(days=step)
            if self.cal.is_business_day(x):
                left -= 1
        return x

    def win(self, xs: list[date], roll: bool = True) -> list[str]:
        ys = sorted({self.rollf(x) if roll else x for x in xs})
        return [y.isoformat() for y in ys if self.series_start <= y <= self.horizon]

    # output
    def para(self, n: int | None, heading: str, *sentences: str) -> None:
        body = " ".join(sentences)
        self.paragraphs.append(f"{n}. {heading}. {body}" if n else body)

    def gold_add(self, phrase: str, sentence: str, kind: str, dates: list[str], typ: str, party: str | None,
                 status: str = "resolved", trap: str | None = None) -> None:
        assert phrase in sentence, (phrase, sentence)
        if self.last_conflict:
            status, trap = "conflict", "number-conflict"
            self.last_conflict = False
        self.gold.append(Gold(phrase, sentence, kind, status, dates, typ, party, trap))

    def ob(self, options: list[str], phrase: str) -> str:
        return self.wording(options).format(p=phrase)


def _monthly(g: _G, day: int | None, business_last: bool = False) -> list[date]:
    out, y, m = [], g.series_start.year, g.series_start.month
    while date(y, m, 1) <= g.horizon:
        last = calendar.monthrange(y, m)[1]
        if business_last:
            x = date(y, m, last)
            while not g.cal.is_business_day(x):
                x -= timedelta(days=1)
        else:
            x = date(y, m, min(day or 1, last))
        out.append(x)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _entity(name: str) -> str:
    return "a limited liability company" if name.endswith("LLC") else "a corporation"


def _parties(g: _G) -> tuple[str, str]:
    a, b = g.rng.sample(COMPANIES, 2)
    return a, b


# ---- shared trap clauses ------------------------------------------------------------------------

UNDEFINED = ["{actor} shall complete the installation walkthrough {p}.",
             "{actor} shall deliver the configured system {p}.",
             "{actor} will finish the site setup {p}.",
             "{actor} shall complete the go-live checklist {p}."]
CYCLE = ["{payer} shall pay the setup fee no later than {m} days after the Possession Date.",
         "The setup fee is payable by {payer} no later than {m} days after the Possession Date.",
         "{payer} shall remit the setup fee no later than {m} days after the Possession Date.",
         "{payer} will settle the setup charge no later than {m} days after the Possession Date."]


def _traps(g: _G, n: int, actor: str, payer: str, p_undefined: float) -> int:
    if g.rng.random() < p_undefined:
        name = g.rng.choice(["Installation Date", "Go-Live Date", "Acceptance Date"])
        phrase = f"within {g.num(g.rng.choice([10, 15, 30]))} days after the {name}"
        s = g.wording(UNDEFINED).format(actor=actor, p=phrase)
        g.para(n, "Implementation", s)
        g.gold_add(phrase, s, "relative", [], "delivery", actor, "unresolved", "undefined-anchor")
        g.traps.append("undefined-anchor")
        n += 1
    if g.rng.random() < 0.2:
        a = g.num(g.rng.choice([5, 10]), conflict_ok=False)
        m = g.num(g.rng.choice([15, 30]), conflict_ok=False)
        d1 = f'"Possession Date" means the date that is {a} days after the Access Date.'
        d2 = '"Access Date" means the Possession Date.'
        s = g.wording(CYCLE).format(payer=payer, m=m)
        phrase = f"no later than {m} days after the Possession Date"
        g.para(n, "Possession", d1, d2, s)
        g.gold_add(phrase, s, "relative", [], "payment", payer, "unresolved", "cycle")
        g.anchors.update({"possession date": None, "access date": None})
        g.traps.append("cycle")
        n += 1
    if g.roll:
        g.para(n, "Business Days", "If any date for performance under this Agreement falls on a day that is not a "
               "Business Day, such date shall be extended to the next succeeding Business Day.")
        n += 1
    return n


# ---- contract builders --------------------------------------------------------------------------

def _lease(g: _G) -> None:
    L, T = _parties(g)
    g.anchors["effective date"] = g.eff.isoformat()
    g.para(None, "", f'This Commercial Lease (this "Lease") is made as of {g.d(g.eff)} (the "Effective Date") by and '
           f'between {L}, {_entity(L)} ("Landlord"), and {T}, {_entity(T)} ("Tenant").')
    c = g.rng.choice([10, 15, 30, 45, 60])
    if g.rng.random() < 0.4:
        comm = g.bdays(g.eff, c)
        g.para(1, "Commencement", f'"Commencement Date" means the date that is {g.num(c, False)} Business Days after '
               "the Effective Date.")
    else:
        comm = g.eff + timedelta(days=c)
        g.para(1, "Commencement", f'"Commencement Date" means the date that is {g.num(c, False)} days after the '
               "Effective Date.")
    g.series_start = comm
    g.anchors["commencement date"] = comm.isoformat()
    years = g.rng.choice([3, 5, 7, 10])
    exp = _months(comm, 12 * years) - timedelta(days=1)
    g.anchors["expiration date"] = exp.isoformat()
    g.para(2, "Term", f'The initial term of this Lease (the "Initial Term") shall be {g.num(years, False)} years '
           "commencing on the Commencement Date.")
    day = g.rng.choice([1, 1, 5, 15])
    phrase = f"on the {g.ordinal(day)} day of each calendar month"
    s = g.ob(["Tenant shall pay Base Rent in advance {p} during the Term, without demand or offset.",
              "Monthly installments of Base Rent are payable by Tenant {p}.",
              "Tenant shall remit each installment of Base Rent {p}.",
              "Base Rent for the Premises shall be paid by Tenant {p} at the address Landlord designates."], phrase)
    g.para(3, "Rent", s)
    g.gold_add(phrase, s, "recurring", g.win(_monthly(g, day)), "payment", "Tenant")
    phrase = f"within {g.num(g.rng.choice([5, 10]))} days after the date due"
    s = g.ob(["If any installment of Rent is not received {p}, Tenant shall pay Landlord a late charge equal to five "
              "percent of the overdue amount.",
              "Tenant shall pay a late fee on any Rent not received {p}.",
              "Any amount owed by Tenant and not paid {p} shall bear a late charge.",
              "Tenant shall owe a late charge on each installment of Rent not paid {p}."], phrase)
    g.para(4, "Late Charge", s)
    g.gold_add(phrase, s, "event", [], "payment", "Tenant", "event")
    n = g.rng.choice([5, 10, 15, 30])
    phrase = f"no later than {g.num(n)} days prior to the Commencement Date"
    s = g.ob(["Tenant shall deliver to Landlord a certificate of insurance evidencing the coverage required by this "
              "Lease {p}.",
              "Tenant shall furnish Landlord with evidence of the liability coverage required under this Lease {p}.",
              "Tenant must provide certificates of insurance naming Landlord as additional insured {p}.",
              "Tenant shall provide proof that the liability policies required by this Lease are in force {p}."], phrase)
    g.para(5, "Insurance", s)
    g.gold_add(phrase, s, "relative", [g.rollf(comm - timedelta(days=n)).isoformat()], "insurance", "Tenant")
    n = g.rng.choice([90, 120, 180, 270])
    phrase = f"no later than {g.num(n)} days prior to the expiration of the Initial Term"
    s = g.ob(["Tenant may extend the Term for one additional period of five years by giving Landlord written notice {p}.",
              "Tenant shall have the option to renew this Lease for one further term of five years, exercisable by "
              "written notice delivered {p}.",
              "To exercise its extension option, Tenant must notify Landlord in writing {p}.",
              "Tenant may continue its occupancy for an extension period only if Tenant tells Landlord in writing {p}."],
             phrase)
    g.para(6, "Renewal Option", s)
    g.gold_add(phrase, s, "relative", [g.rollf(exp - timedelta(days=n)).isoformat()], "renewal", "Tenant")
    k = 7
    if g.rng.random() < 0.7:
        yrs = g.rng.choice([2, 3])
        etd = _months(comm, 12 * yrs)
        g.anchors["early termination date"] = etd.isoformat()
        n = g.rng.choice([90, 180])
        phrase = f"not less than {g.num(n)} days prior to the Early Termination Date"
        s = g.ob(["Tenant may terminate this Lease effective as of the Early Termination Date by giving Landlord "
                  "written notice {p}.",
                  "Tenant may end this Lease as of the Early Termination Date provided Tenant notifies Landlord in "
                  "writing {p}.",
                  "Tenant shall have a one-time right to cancel this Lease as of the Early Termination Date upon "
                  "written notice given {p}.",
                  "Tenant may elect to surrender the Premises as of the Early Termination Date by notice to "
                  "Landlord {p}."], phrase)
        g.para(k, "Early Termination", f'"Early Termination Date" means the {int_to_ordinal_word(yrs)} anniversary '
               "of the Commencement Date.", s)
        g.gold_add(phrase, s, "relative", [g.rollf(etd - timedelta(days=n)).isoformat()], "termination", "Tenant")
        k += 1
    n = g.rng.choice([90, 120])
    phrase = f"within {g.num(n)} days after the end of each calendar year"
    s = g.ob(["Tenant shall deliver to Landlord annual financial statements certified by an officer of Tenant {p}.",
              "Tenant shall furnish its year-end balance sheet and income statement {p}.",
              "Tenant shall submit an annual report of gross sales at the Premises {p}.",
              "Tenant shall provide Landlord with a summary of gross sales for the prior year {p}."], phrase)
    g.para(k, "Financial Statements", s)
    ends = [date(y, 12, 31) + timedelta(days=n) for y in range(comm.year, g.horizon.year + 1)]
    g.gold_add(phrase, s, "recurring", g.win(ends), "reporting", "Tenant")
    k += 1
    n = g.rng.choice([10, 15, 20])
    phrase = f"no later than {g.num(n)} Business Days after the Effective Date"
    s = g.ob(["Landlord shall substantially complete the Landlord Work {p}.",
              "Landlord shall deliver possession of the Premises with the Landlord Work complete {p}.",
              "Landlord shall finish the improvements described in Exhibit B {p}.",
              "Landlord will hand over the Premises in broom-clean condition {p}."], phrase)
    g.para(k, "Landlord Work", s)
    g.gold_add(phrase, s, "relative", [g.bdays(g.eff, n).isoformat()], "delivery", "Landlord")
    k += 1
    if g.rng.random() < 0.5:
        phrase = "on each anniversary of the Commencement Date"
        s = g.ob(["Tenant shall deliver renewal certificates of insurance {p}.",
                  "Tenant shall furnish updated evidence of its liability coverage {p}.",
                  "Tenant must provide Landlord with current certificates of insurance {p}.",
                  "Tenant shall confirm in writing that its required policies remain in force {p}."], phrase)
        g.para(k, "Insurance Renewals", s)
        dates = []
        i = 1
        while (x := _months(comm, 12 * i)) <= g.horizon:
            dates.append(x)
            i += 1
        g.gold_add(phrase, s, "recurring", g.win(dates), "insurance", "Tenant")
        k += 1
    n = g.rng.choice([10, 15, 30])
    phrase = f"within {g.num(n)} days after the expiration of the Initial Term"
    s = g.ob(["Tenant shall remove its signage and repair any damage caused by the removal {p}.",
              "Tenant shall remove its trade fixtures from the Premises {p}.",
              "Tenant shall restore the storefront to its original condition {p}.",
              "Tenant shall remove all cabling installed by or for Tenant {p}."], phrase)
    g.para(k, "Surrender", s)
    g.gold_add(phrase, s, "relative", [g.rollf(exp + timedelta(days=n)).isoformat()], "other", "Tenant")
    k = _traps(g, k + 1, "Landlord", "Tenant", 0.2)
    g.para(k, "Notices", "Notices to Landlord shall be sent to notices@example.com.")


def _renew_ends(g: _G, start: date, months: int, renew: int) -> list[date]:
    out, k = [], 0
    while True:
        e = _months(start, months + k * renew) - timedelta(days=1)
        if e > _months(g.horizon, 24):
            return out
        out.append(e)
        k += 1


def _saas(g: _G) -> None:
    P, C = _parties(g)
    g.anchors["effective date"] = g.eff.isoformat()
    g.para(None, "", f'This Subscription Agreement (this "Agreement") is entered into as of {g.d(g.eff)} (the '
           f'"Effective Date") between {P}, {_entity(P)} ("Provider"), and {C}, {_entity(C)} '
           '("Customer").')
    months = g.rng.choice([12, 24, 36])
    as_years = g.rng.random() < 0.6
    length = f"{g.num(months // 12, False)} years" if as_years else f"{g.num(months, False)} months"
    if as_years and months == 12:
        length = f"{g.num(1, False)} year"
    g.para(1, "Term", f"The initial subscription term shall be {length} commencing on the Effective Date (the "
           '"Initial Term").')
    exp = _months(g.eff, months) - timedelta(days=1)
    g.anchors["expiration date"] = exp.isoformat()
    renew_years = g.rng.choice([1, 1, 2])
    ends = _renew_ends(g, g.eff, months, 12 * renew_years)
    n = g.rng.choice([30, 60, 90])
    lt = g.num(renew_years, False)
    phrase = f"at least {g.num(n)} days prior to the end of the then-current term"
    s = g.ob([f"This Agreement shall automatically renew for successive {lt} year renewal terms unless either party "
              "gives written notice of non-renewal {p}.",
              "Unless either party notifies the other in writing {p}, this Agreement will automatically renew for "
              f"additional {lt} year periods.",
              f"The subscription will automatically renew for consecutive {lt} year terms unless either party gives "
              "notice of non-renewal {p}.",
              f"Either party may prevent this Agreement from automatically renewing for further {lt} year terms by "
              "notice given {p}."], phrase)
    g.para(2, "Renewal", s)
    g.gold_add(phrase, s, "renewal", g.win([e - timedelta(days=n) for e in ends]), "renewal", "Either party")
    n = g.rng.choice([15, 30, 45])
    if g.rng.random() < 0.3:
        phrase = f"net {g.num(n, False)}"
        s = g.ob(["Customer shall pay all fees on terms of {p}.", "All undisputed invoices shall be paid by Customer "
                  "on terms of {p}.", "Customer will settle each invoice on terms of {p}.",
                  "Customer agrees to remit the subscription charges on terms of {p}."], phrase)
        kind = "event"
    else:
        phrase = f"within {g.num(n)} days after the date of invoice"
        s = g.ob(["Customer shall pay all fees {p}.", "All undisputed invoices shall be paid by Customer {p}.",
                  "Customer will settle each invoice {p}.", "Customer agrees to remit the subscription charges {p}."],
                 phrase)
        kind = "event"
    g.para(3, "Fees", s)
    g.gold_add(phrase, s, kind, [], "payment", "Customer", "event")
    n = g.rng.choice([30, 45, 60])
    phrase = f"at least {g.num(n)} days prior to the end of the then-current term"
    s = g.ob(["Provider shall give Customer written notice of any increase in fees {p}.",
              "Provider must notify Customer of any change to the pricing {p}.",
              "Provider will inform Customer in writing of any fee adjustment {p}.",
              "Provider shall announce any new subscription pricing to Customer {p}."], phrase)
    g.para(4, "Price Changes", s)
    g.gold_add(phrase, s, "recurring", g.win([e - timedelta(days=n) for e in ends]), "notice", "Provider")
    mo, dy = g.rng.choice([(3, 15), (6, 30), (9, 1), (1, 31), (2, 29)])
    phrase = f"annually on {MONTH_NAMES[mo]} {dy}"
    s = g.ob(["Provider shall deliver to Customer a copy of its most recent SOC 2 Type II report {p}.",
              "Provider shall make its independent security audit summary available to Customer {p}.",
              "Provider will furnish its annual penetration test report {p}.",
              "Provider shall share the results of its third-party security assessment with Customer {p}."], phrase)
    g.para(5, "Security Reports", s)
    xs = [date(y, mo, min(dy, calendar.monthrange(y, mo)[1])) for y in range(g.eff.year, g.horizon.year + 1)]
    g.gold_add(phrase, s, "recurring", g.win(xs), "reporting", "Provider")
    phrase = f"within {g.num(g.rng.choice([30, 60]))} days after termination of this Agreement"
    s = g.ob(["Provider shall return all Customer Data in a standard export format {p}.",
              "Upon request, Provider shall make Customer Data available for download {p}.",
              "Provider shall deliver a final export of Customer Data {p}.",
              "Provider will hand back all Customer Data {p}."], phrase)
    g.para(6, "Data Return", s)
    g.gold_add(phrase, s, "event", [], "delivery", "Provider", "event")
    phrase = f"for {g.num(g.rng.choice([2, 3, 5]))} years after termination of this Agreement"
    s = g.ob(["The obligations in this Section shall survive {p}.",
              "These confidentiality obligations shall remain binding {p}.",
              "This Section shall survive and remain in effect {p}.",
              "The restrictions in this Section continue {p}."], phrase)
    g.para(7, "Confidentiality", "Each party shall protect the other party's Confidential Information.", s)
    g.gold_add(phrase, s, "event", [], "confidentiality_survival", None, "event")
    phrase = f"upon {g.num(g.rng.choice([30, 60, 90]))} days' prior written notice"
    s = g.ob(["Either party may terminate this Agreement for convenience {p}.",
              "Either party may end this Agreement without cause {p}.",
              "Either party may cancel the subscription {p} to the other party.",
              "Either party may withdraw from this Agreement for any reason {p}."], phrase)
    g.para(8, "Termination", s)
    g.gold_add(phrase, s, "event", [], "termination", "Either party", "event")
    k = _traps(g, 9, "Provider", "Customer", 0.35)
    g.para(k, "Notices", "Notices to Provider shall be sent to legal@example.com.")


def _vendor(g: _G) -> None:
    Cl, V = _parties(g)
    g.anchors["effective date"] = g.eff.isoformat()
    g.para(None, "", f'This Services Agreement (this "Agreement") is dated as of {g.d(g.eff)} (the "Effective Date") '
           f'and is between {Cl}, {_entity(Cl)} ("Client"), and {V}, {_entity(V)} ("Vendor").')
    n = g.rng.choice([7, 10, 14, 15])
    ssd = g.eff + timedelta(days=n)
    g.anchors["services start date"] = ssd.isoformat()
    g.para(1, "Start", f'"Services Start Date" means the date that is {g.num(n, False)} days after the Effective Date.')
    exp = date(g.eff.year + g.rng.choice([1, 2]), 12, 31)
    g.anchors["expiration date"] = exp.isoformat()
    g.para(2, "Term", f"This Agreement shall expire on {g.d(exp)} unless terminated earlier.")
    x = g.eff + timedelta(days=g.rng.randint(60, 200))
    phrase = g.d(x)
    s = g.ob(["Vendor shall complete and deliver the Deliverables described in Exhibit A on or before {p}.",
              "Vendor shall hand over the final work product no later than {p}.",
              "Vendor must ship the completed units to Client by {p}.",
              "Vendor shall finish all milestones in the Statement of Work by {p}."], phrase)
    g.para(3, "Deliverables", s)
    g.gold_add(phrase, s, "absolute", [x.isoformat()], "delivery", "Vendor")
    last = g.rng.random() < 0.6
    phrase = "on the last business day of each month" if last else f"on the {g.ordinal(5)} business day of each month"
    s = g.ob(["Vendor shall deliver a written status report to Client {p}.",
              "Vendor shall submit a summary of hours worked and progress made {p}.",
              "Vendor shall provide Client with a monthly progress report {p}.",
              "Vendor shall send Client an account of open issues and completed tasks {p}."], phrase)
    g.para(4, "Status Reports", s)
    if last:
        xs = _monthly(g, None, business_last=True)
    else:
        xs, y, m = [], g.series_start.year, g.series_start.month
        while date(y, m, 1) <= g.horizon:
            xs.append(g.bdays(date(y, m, 1) - timedelta(days=1), 5))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    g.gold_add(phrase, s, "recurring", g.win(xs, roll=False), "reporting", "Vendor")
    phrase = f"within {g.num(g.rng.choice([30, 45, 60]))} days after receipt of a proper invoice"
    s = g.ob(["Client shall pay each undisputed invoice {p}.", "Undisputed amounts are payable by Client {p}.",
              "Client will remit payment of approved charges {p}.",
              "Client shall settle Vendor's charges for accepted Services {p}."], phrase)
    g.para(5, "Payment", s)
    g.gold_add(phrase, s, "event", [], "payment", "Client", "event")
    n = g.rng.choice([5, 10])
    phrase = f"within {g.num(n)} Business Days after the Services Start Date"
    s = g.ob(["Vendor shall deliver certificates of insurance evidencing the required coverage {p}.",
              "Vendor shall furnish evidence of its general liability and workers compensation coverage {p}.",
              "Vendor must name Client as an additional insured and provide the endorsement {p}.",
              "Vendor shall provide proof that the required policies are in force {p}."], phrase)
    g.para(6, "Insurance", s)
    g.gold_add(phrase, s, "relative", [g.bdays(ssd, n).isoformat()], "insurance", "Vendor")
    n = g.rng.choice([3, 6])
    phrase = f"no later than {g.num(n)} months after the Services Start Date"
    s = g.ob(["Vendor shall deliver a written performance review report to Client {p}.",
              "Vendor shall present a service level summary to Client {p}.",
              "Vendor shall prepare a written assessment of service levels {p}.",
              "Vendor shall give Client a performance scorecard {p}."], phrase)
    g.para(7, "Performance Review", s)
    g.gold_add(phrase, s, "relative", [g.rollf(_months(ssd, n)).isoformat()], "reporting", "Vendor")
    phrase = f"upon {g.num(g.rng.choice([15, 30]))} days' prior written notice"
    s = g.ob(["Client may terminate this Agreement for convenience {p} to Vendor.",
              "Client may end the engagement at any time {p} to Vendor.",
              "Client may cancel any Statement of Work {p} to Vendor.",
              "Client may wind down the Services {p} to Vendor."], phrase)
    g.para(8, "Termination", s)
    g.gold_add(phrase, s, "event", [], "termination", "Client", "event")
    n = g.rng.choice([30, 60])
    phrase = f"no later than {g.num(n)} days after the expiration of this Agreement"
    s = g.ob(["Vendor shall submit its final invoice {p}.", "Vendor must send its last bill for the Services {p}.",
              "Vendor shall present all remaining charges to Client {p}.",
              "Vendor shall issue a closing statement of amounts owed {p}."], phrase)
    g.para(9, "Final Invoice", s)
    g.gold_add(phrase, s, "relative", [g.rollf(exp + timedelta(days=n)).isoformat()], "payment", "Vendor")
    n = g.rng.choice([5, 10, 14])
    phrase = f"within {g.num(n)} days after the Effective Date"
    s = g.ob(["Vendor shall designate a project manager and inform Client of the name {p}.",
              "Vendor shall complete background checks for all assigned personnel {p}.",
              "Vendor shall attend a kickoff meeting with Client {p}.",
              "Vendor shall complete Client's vendor onboarding questionnaire {p}."], phrase)
    g.para(10, "Personnel", s)
    g.gold_add(phrase, s, "relative", [g.rollf(g.eff + timedelta(days=n)).isoformat()], "other", "Vendor")
    k = _traps(g, 11, "Vendor", "Client", 0.25)
    g.para(k, "Notices", "Notices to Vendor shall be sent to contracts@example.com.")


def _nda(g: _G) -> None:
    A, B = _parties(g)
    g.anchors["effective date"] = g.eff.isoformat()
    g.para(None, "", f'This Mutual Nondisclosure Agreement (this "Agreement") is entered into as of {g.d(g.eff)} (the '
           f'"Effective Date") by and between {A}, {_entity(A)} ("Company"), and {B}, {_entity(B)} '
           '("Recipient").')
    exp = _months(g.eff, 12 * g.rng.choice([1, 2, 3])) - timedelta(days=1)
    g.anchors["expiration date"] = exp.isoformat()
    g.para(1, "Term", f"This Agreement shall expire on {g.d(exp)}.")
    phrase = f"within {g.num(g.rng.choice([10, 15, 30]))} days after Company's written request"
    s = g.ob(["Recipient shall return or destroy all Confidential Information {p}.",
              "Recipient shall deliver all copies of Confidential Information to Company {p}.",
              "Recipient must give back all documents containing Confidential Information {p}.",
              "Recipient shall erase all electronic copies of Confidential Information and confirm the erasure {p}."],
             phrase)
    g.para(2, "Return of Materials", s)
    g.gold_add(phrase, s, "event", [], "delivery", "Recipient", "event")
    n = g.rng.choice([2, 3, 5])
    phrase = f"for {g.num(n)} years after the expiration of this Agreement"
    s = g.ob(["Recipient's obligations of confidentiality shall survive {p}.",
              "Recipient's duty to protect Confidential Information shall survive {p}.",
              "Recipient's obligations under this Section continue {p}.",
              "Recipient's duties of non-use and non-disclosure remain in force {p}."], phrase)
    g.para(3, "Survival", s)
    g.gold_add(phrase, s, "relative", [g.rollf(_months(exp, 12 * n)).isoformat()], "confidentiality_survival",
               "Recipient")
    phrase = f"within {g.num(g.rng.choice([2, 3, 5]))} Business Days after receipt of a subpoena"
    s = g.ob(["Recipient shall notify Company in writing of any compelled disclosure {p}.",
              "Recipient must give Company notice of any court order requiring disclosure {p}.",
              "Recipient shall inform Company of any legal demand for Confidential Information {p}.",
              "Recipient shall alert Company to any government request for Confidential Information {p}."], phrase)
    g.para(4, "Compelled Disclosure", s)
    g.gold_add(phrase, s, "event", [], "notice", "Recipient", "event")
    phrase = "on each anniversary of the Effective Date"
    s = g.ob(["Recipient shall deliver a written certification of compliance with this Agreement {p}.",
              "Recipient shall provide a signed compliance report {p}.",
              "Recipient shall confirm in writing its compliance with this Agreement {p}.",
              "Recipient shall attest to its handling of Confidential Information {p}."], phrase)
    g.para(5, "Certification", s)
    xs, i = [], 1
    while (x := _months(g.eff, 12 * i)) <= g.horizon:
        xs.append(x)
        i += 1
    g.gold_add(phrase, s, "recurring", g.win(xs), "reporting", "Recipient")
    k = _traps(g, 6, "Recipient", "Recipient", 0.2)
    g.para(k, "Notices", "Notices to Company shall be sent to privacy@example.com.")


def _equipment(g: _G) -> None:
    A, B = _parties(g)
    g.anchors["effective date"] = g.eff.isoformat()
    g.para(None, "", f'This Equipment Rental Agreement (this "Agreement") is made as of {g.d(g.eff)} (the "Effective '
           f'Date") between {A}, {_entity(A)} ("Lessor"), and {B}, {_entity(B)} ("Lessee").')
    n = g.rng.choice([3, 5, 10])
    dd = g.bdays(g.eff, n)
    g.anchors["delivery date"] = dd.isoformat()
    g.para(1, "Delivery", f'"Delivery Date" means the date that is {g.num(n, False)} Business Days after the Effective '
           "Date.")
    months = g.rng.choice([6, 12, 18, 24])
    exp = _months(dd, months) - timedelta(days=1)
    g.anchors["expiration date"] = exp.isoformat()
    g.para(2, "Rental Period", f"The rental period shall be {g.num(months, False)} months beginning on the Delivery "
           'Date (the "Rental Period").')
    day = g.rng.choice([1, 10, 15])
    phrase = f"on the {g.ordinal(day)} day of each month"
    s = g.ob(["Lessee shall pay monthly rent for the Equipment {p}.", "Rental charges are payable by Lessee {p}.",
              "Lessee shall remit the monthly rental amount {p}.", "Lessee will make each periodic installment {p}."],
             phrase)
    g.para(3, "Rent", s)
    g.gold_add(phrase, s, "recurring", g.win(_monthly(g, day)), "payment", "Lessee")
    n = g.rng.choice([1, 2, 3])
    phrase = f"not later than {g.num(n)} Business Days prior to the Delivery Date"
    if n == 1:
        phrase = phrase.replace("Days", "Day")
    s = g.ob(["Lessee shall provide Lessor with a certificate of insurance covering the Equipment {p}.",
              "Lessee shall furnish evidence of property coverage for the Equipment {p}.",
              "Lessee must name Lessor as loss payee and deliver the endorsement {p}.",
              "Lessee shall show that the required policies are in force {p}."], phrase)
    g.para(4, "Insurance", s)
    g.gold_add(phrase, s, "relative", [g.bdays(dd, -n).isoformat()], "insurance", "Lessee")
    n = g.rng.choice([5, 10, 15])
    phrase = f"within {g.num(n)} days after the expiration of the Rental Period"
    s = g.ob(["Lessee shall return the Equipment to Lessor in good working order {p}.",
              "Lessee shall ship the Equipment back to Lessor's yard {p}.",
              "Lessee must make the Equipment available for pickup {p}.",
              "Lessee shall surrender the Equipment at the original delivery site {p}."], phrase)
    g.para(5, "Return", s)
    g.gold_add(phrase, s, "relative", [g.rollf(exp + timedelta(days=n)).isoformat()], "delivery", "Lessee")
    n = g.rng.choice([10, 15, 30])
    phrase = f"within {g.num(n)} days after the end of each calendar quarter"
    s = g.ob(["Lessee shall deliver a maintenance report for the Equipment {p}.",
              "Lessee shall send Lessor its maintenance log {p}.",
              "Lessee shall provide a usage and service hours summary {p}.",
              "Lessee shall submit meter readings and inspection notes {p}."], phrase)
    g.para(6, "Maintenance Reports", s)
    q_end_month = ((g.series_start.month - 1) // 3) * 3 + 3
    ends, y, m = [], g.series_start.year, q_end_month
    while date(y, m, 1) <= g.horizon:
        ends.append(date(y, m, calendar.monthrange(y, m)[1]) + timedelta(days=n))
        y, m = (y + 1, m - 9) if m > 9 else (y, m + 3)
    g.gold_add(phrase, s, "recurring", g.win(ends), "reporting", "Lessee")
    phrase = f"upon {g.num(g.rng.choice([10, 15, 30]))} days' written notice"
    s = g.ob(["Lessor may terminate this Agreement {p} if Lessee fails to cure a payment default.",
              "Lessor may end this Agreement {p} after an uncured default.",
              "Lessor may cancel this rental {p} if any payment is overdue.",
              "Lessor may repossess the Equipment and close out this Agreement {p} after an uncured default."], phrase)
    g.para(7, "Termination", s)
    g.gold_add(phrase, s, "event", [], "termination", "Lessor", "event")
    k = _traps(g, 8, "Lessor", "Lessee", 0.2)
    g.para(k, "Notices", "Notices to Lessor shall be sent to rentals@example.com.")


BUILDERS = {"lease": _lease, "saas": _saas, "vendor": _vendor, "nda": _nda, "equipment": _equipment}


def generate(kind: str, seed: int, split: str = "all") -> Contract:
    if kind not in BUILDERS:
        raise ValueError(f"unknown contract kind {kind!r}; choose from {', '.join(KINDS)}")
    rng = random.Random(f"{kind}:{seed}:{split}")
    g = _G(rng, split, kind)
    BUILDERS[kind](g)
    return Contract(kind, seed, g.order, TITLES[kind], g.paragraphs, g.gold, g.anchors,
                    sorted(set(g.traps)), split, [p[:1].isdigit() for p in g.paragraphs])


def corpus(per_kind: int, seed: int = 0, split: str = "all") -> list[Contract]:
    return [generate(k, seed + i, split) for k in KINDS for i in range(per_kind)]


def classifier_dataset(split: str, per_kind: int = 40, seed: int = 1000) -> tuple[list[str], list[str]]:
    """(sentences, labels) harvested from generated contracts' ground truth."""
    texts, labels = [], []
    for c in corpus(per_kind, seed, split):
        for gd in c.gold:
            texts.append(gd.sentence)
            labels.append(gd.type)
    return texts, labels


# ---- writers ------------------------------------------------------------------------------------

def write_docx(contract: Contract, path: str | Path) -> None:
    """A minimal valid .docx; numbered paragraphs use real Word numbering (numbering.xml), not typed labels."""
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    paras = [f'<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>{escape(contract.title)}</w:t></w:r></w:p>']
    for text, numbered in zip(contract.paragraphs, contract.numbered, strict=True):
        if numbered:
            text = text.split(". ", 1)[1]
            ppr = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
        else:
            ppr = ""
        paras.append(f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>'
                + "".join(paras) + "</w:body></w:document>")
    numbering = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {W}>'
                 '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
                 '<w:lvlText w:val="%1."/></w:lvl><w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/>'
                 '<w:lvlText w:val="(%2)"/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>'
                 "</w:num></w:numbering>")
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
             'wordprocessingml.document.main+xml"/>'
             '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.'
             'wordprocessingml.numbering+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/></Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'numbering" Target="numbering.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", types), ("_rels/.rels", rels), ("word/document.xml", document),
                           ("word/numbering.xml", numbering), ("word/_rels/document.xml.rels", doc_rels)):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)


def write_contract(contract: Contract, out_dir: str | Path, fmt: str = "txt") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{contract.kind}-{contract.seed:03d}"
    path = out / f"{stem}.{fmt}"
    if fmt == "docx":
        write_docx(contract, path)
    elif fmt == "md":
        path.write_text(contract.markdown(), encoding="utf-8", newline="\n")
    else:
        path.write_text(contract.text(), encoding="utf-8", newline="\n")
    (out / f"{stem}.truth.json").write_text(json.dumps(contract.truth(), indent=2) + "\n", encoding="utf-8",
                                            newline="\n")
    return path
