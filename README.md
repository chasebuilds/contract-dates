# contract-dates

Read a contract or lease and get a calendar of what is due when: renewal and notice deadlines, rent and
payment schedules, termination windows, insurance certificates and reporting obligations. Every date comes
with the clause it was read from and the arithmetic that produced it.

It is the companion to [doc-diff](https://github.com/chasebuilds/doc-diff): doc-diff shows what changed
between two versions of a contract, contract-dates pulls the deadlines out of one.

![HTML report, overview](docs/report-overview.png)

- **Inputs:** `.docx` (read straight from the zip, list numbering included), `.pdf` with a text layer
  (optional `pypdf`), `.txt`, `.md`.
- **Outputs:** a deadlines table (terminal, CSV or JSON), an ICS calendar with reminders, and a
  self-contained HTML report (timeline, anchor graph, highlighted clauses, review list).
- **No LLM.** Regular expressions and date rules, plus a small naive Bayes classifier for the obligation
  type. The core uses only the Python standard library.

> Not legal advice. This reads text with rules. Always check every date against the signed contract.

## Install

```bash
pip install -e .            # core, stdlib only
pip install -e ".[pdf]"     # adds pypdf for PDF input
pip install -e ".[dev]"     # pytest, ruff, pypdf
```

Python 3.11 or newer. Works the same on Windows, macOS and Linux.

## Usage

```bash
contract-dates extract lease.docx                    # table in the terminal
contract-dates extract lease.docx -o deadlines.csv   # or .json
contract-dates extract lease.docx --html report.html
contract-dates calendar lease.docx -o lease.ics --remind 30,7,1
contract-dates explain lease.docx d04                # how one date was computed
contract-dates explain lease.docx "Commencement"     # search by text or anchor name
contract-dates generate --kind all --count 3 -o out/contracts --format docx
contract-dates eval --per-kind 40 --markdown eval/results.md
```

Options shared by `extract`, `calendar` and `explain`:

| Option | Default | Meaning |
|---|---|---|
| `--date-order US\|EU` | `US` | read `03/01/2027` as March 1 (US) or 3 January (EU) |
| `--holidays us-federal\|none` | `us-federal` | holiday set for business-day counts |
| `--extra-holiday YYYY-MM-DD` | | add a closure day (repeatable) |
| `--as-of YYYY-MM-DD` | Effective Date | where the calendar window starts |
| `--horizon YEARS` | `3` | how far recurring and renewal dates are expanded |
| `--leap clamp\|roll` | `clamp` | month-end rule (see below) |
| `--rules-only` | off | type obligations with keyword rules only |

`extract --fail-on-review` exits with code 2 when anything needs review, for use in scripts.

Example, on [examples/vendor-068.txt](examples/vendor-068.txt) (a generated contract with every trap in it):

```text
ID   NEXT DATE         TYPE         WHO     STATUS      TEXT
d01  2027-04-17        delivery     Vendor  resolved    April 17, 2027
d02  2027-01-29 (+35)  reporting    Vendor  resolved    on the last business day of each month
d03  -                 payment      Client  conflict    within forty-five (90) days after receipt of a proper inv...
d04  2027-01-25        insurance    Vendor  resolved    within five (5) Business Days after the Services Start Date
d05  2027-04-19        reporting    Vendor  resolved    no later than three (3) months after the Services Start Date
d06  -                 termination  Client  event       upon fifteen (15) days' prior written notice
d07  2029-03-01        payment      Vendor  resolved    no later than sixty days after the expiration of this Agr...
d08  2027-01-15        other        Vendor  resolved    within five (5) days after the Effective Date
d09  -                 delivery     Vendor  unresolved  within fifteen (15) days after the Acceptance Date
d10  -                 payment      Client  unresolved  no later than fifteen (15) days after the Possession Date

6 item(s) need review:
  - [conflict] within forty-five (90) days after ... "forty-five (90)": words say 45, figures say 90; using the words (45) and flagging for review
  - [unresolved] within fifteen (15) days after the Acceptance Date "the Acceptance Date" is never defined in this document
  - [unresolved] no later than fifteen (15) days after the Possession Date Possession Date is part of a circular definition
  - [undefined anchor] acceptance date "acceptance date" is used but never defined
  - [cycle] Access Date -> Possession Date -> Access Date anchors are defined in terms of each other
  - [note]  This contract moves dates that fall on a non-business day to the next business day; ...
```

`explain` on the hand-written [examples/handwritten-office-lease.md](examples/handwritten-office-lease.md):

```text
d05  2031-07-30  [renewal]  Tenant
  1. Found in 4.1 Extension: "not less than nine (9) months before the expiration of the term"
  2. Number: "nine (9)" = 9
  3. Effective Date = 2027-01-15, stated directly (defined in c1: "the 15th day of January, 2027 (...)")
  4. Number: "forty-five (45)" = 45
  5. Commencement Date = Effective Date: 2027-01-15 + 45 calendar days = 2027-03-01
  6. Term: "sixty-two (62)" = 62 months starting on Commencement Date (2027-03-01)
  7. Expiration Date = 2027-03-01 + 62 months - 1 day = 2032-04-30 (a term ends the day before its anniversary)
  8. 2032-04-30 - 9 months = 2031-07-30
  9. Type: renewal (classifier, confidence 1.00); who acts: Tenant
```

From Python:

```python
from contract_dates import Settings, extract_file
from contract_dates.outputs import to_ics

result = extract_file("lease.docx", Settings(date_order="US", horizon_years=5))
for d in result.deadlines:
    print(d.id, d.date, d.obligation, d.party, d.status, d.text)
open("lease.ics", "w", newline="").write(to_ics(result, remind_days=(30, 7)))
```

## The HTML report

One file, no external requests: frosted-glass panels over a painted room, a pill dock to switch views.

- **Overview:** counts, an SVG timeline with one lane per obligation type and dashed lines at anchor dates,
  and the next date of each deadline.
- **Deadlines:** every row with its type, confidence, party, status, the source clause and a "How it was
  computed" list.
- **Anchors:** the dependency graph. Arrows run from an anchor to the dates defined from it; cycles are red,
  undefined anchors are dashed.
- **Clauses:** the contract text with every extracted span highlighted in its type color and linked to its
  row; anchor definitions are underlined.
- **Review:** number conflicts, undefined anchors, cycles, and rules tied to events with no fixed date.

![Anchor graph with a cycle and an undefined anchor](docs/report-anchors.png)

![Clause view](docs/report-clauses.png)

A full example is in [docs/example-report.html](docs/example-report.html).

## How dates are computed

The pipeline: split into clauses, find anchor definitions, resolve them in dependency order, find deadline
expressions sentence by sentence, then type each one and find who acts.

**Absolute dates.** `March 1, 2027`, `Mar. 1st, 2027`, `1 March 2027`, `the 1st day of March, 2027`,
`the first day of March 2027`, `2027-03-01`, and `03/01/2027` or `3-1-27` read by `--date-order`. A
numeric date that only works one way round (`25/12/2027` in US mode) is read the other way and flagged;
an ambiguous one is flagged too. Section numbers such as `12.3.10` are not dates.

**Numbers.** `thirty (30)`, `30`, `thirty`, `one hundred twenty (120)`, `forty-five`. When the words and
the figures disagree (`thirty (60)`), the words win, following the usual drafting rule (UCC 3-114 for
instruments), and the deadline is marked `conflict` for review.

**Anchors.** Defined dates are read from `March 1, 2027 (the "Effective Date")`,
`"Commencement Date" means the date that is thirty (30) days after the Effective Date`,
`"Early Termination Date" means the third anniversary of the Commencement Date`, `"A" means the B`,
`The initial term ... shall be five (5) years commencing on the Commencement Date` and
`This Agreement shall expire on December 31, 2028`. Each anchor points at the anchor it is defined from,
which gives a dependency graph. A depth-first search finds cycles; every anchor in a cycle, and every date
that depends on one, is `unresolved`. References to a capitalized "... Date" that is never defined are
reported as undefined anchors. "Expiration of the Initial Term", "end of the term" and similar all map to
the Expiration Date.

**Arithmetic rules** (`datemath.py`):

| Phrase | Rule |
|---|---|
| N days after X | X + N calendar days. The day of X is not counted. |
| N days before / prior to X | X - N calendar days |
| N business days after X | count N days after X that are not weekends or holidays |
| N months / years after X | same day number N months later; if that day does not exist, the last day of the month (Jan 31 + 1 month = Feb 28, or Feb 29 in a leap year). Always computed from the original date, never chained, so Jan 31 + 2 months = Mar 31. |
| Anniversary of Feb 29 | Feb 28 in common years (same clamp rule). `--leap roll` uses Mar 1 instead. |
| Term of N years commencing S | ends on (S + N years) - 1 day |
| next business day convention | applied only if the contract has a clause that moves non-business days to the next business day; then every computed date is rolled forward, stated dates are left alone |

**Holidays.** US federal holidays are computed by rule for any year (5 U.S.C. 6103): fixed dates, nth
weekdays (MLK Day, Presidents Day, Memorial Day, Labor Day, Columbus Day, Thanksgiving) and Juneteenth from
2021. A fixed-date holiday on a Saturday is observed the Friday before, on a Sunday the Monday after, so New
Year's Day 2028 (a Saturday) is observed on December 31, 2027. The tests check this against the published
OPM schedules for 2022 and 2023.

**Recurring obligations.** `on the first day of each calendar month`, `on the last business day of each
month`, `on the fifth business day of each month`, `on each anniversary of the Commencement Date`,
`annually on March 15`, `within 90 days after the end of each calendar year` (or quarter, or month). Series
start at the Commencement Date if there is one, otherwise the Effective Date, unless the sentence says
"starting on the Rent Commencement Date" or similar. They run to the horizon (`--as-of` + `--horizon`
years).

**Auto-renewal.** "This Agreement shall automatically renew for successive one (1) year terms unless either
party gives notice at least 90 days prior to the end of the then-current term" produces a notice deadline
for the initial term and for every renewal term up to the horizon: term end k = start + (initial term + k
renewal terms) - 1 day, deadline = term end - 90 days. Any other "prior to the end of the then-current
term" clause in the same contract (price-change notices, for example) gets the same series.

**Event rules.** "within 30 days after receipt of an invoice", "net 30", "upon 60 days' prior written
notice", "for 3 years after termination" depend on something that has no date yet. They are listed with
status `event` and kept out of the calendar.

**Obligation type.** Strong keyword rules decide first (auto-renewal, insurance, survival, net N). The rest
goes to a multinomial naive Bayes over TF-IDF weighted unigrams and bigrams of the sentence, trained at
first use on the synthetic training split (well under a second). Labels: payment, notice, insurance,
reporting, delivery, renewal, termination, confidentiality survival, other. The confidence shown is the
rule's fixed 0.95 or the model's posterior.

**Who acts.** Party roles come from a known list (Landlord, Tenant, Licensee, Customer, ...) plus any
`("Role")` defined right after a company name. The actor is the nearest subject before the deadline
followed by shall, must, may, will, agrees to and similar; then "payable by Tenant"; then "Recipient's
obligations". "Either party", "Each party" and "Both parties" are kept as written.

**Calendar.** One all-day `VEVENT` per date with one `VALARM` per reminder (`TRIGGER:-P14D`), lines folded
at 75 octets without splitting UTF-8 characters, CRLF line endings, stable UIDs, and a `DTSTAMP` taken
from the as-of date so the same input always gives the same file. Conflicts are included with a `CHECK`
prefix; unresolved and event rules are left out.

## Evaluation

`contract-dates eval` generates contracts with known answers and scores the extractor. Full output, with
confusion matrices: [eval/results.md](eval/results.md).

Corpus: 200 synthetic contracts (40 each of commercial lease, SaaS subscription, vendor services, NDA,
equipment rental), 1,382 planted deadlines, 864 with a fixed expected date.

| Metric | Value |
|---|---|
| Deadline extraction precision / recall | 100.0% / 100.0% |
| Status accuracy (resolved, event, conflict, unresolved) | 100.0% |
| Exact-date accuracy, resolved deadlines (whole series must match) | 100.0% |
| Anchor date accuracy (623 anchors) | 100.0% |
| Party accuracy | 100.0% |
| Obligation type, rules only | 49.2% |
| Obligation type, rules + classifier | 98.6% |
| Traps caught: number conflicts / undefined anchors / cycles | 54/54, 57/57, 39/39 |
| Same corpus with curly quotes and hard line wraps: precision / recall / exact dates | 100.0% / 100.0% / 100.0% |

**How to read this.** The data is synthetic and one author wrote both the generator and the extractor. A
perfect score means the extractor handles the patterns the generator writes, including its traps
(business-day counts across holidays, Feb 29 anniversaries, month-end start dates, conflicting numbers,
undefined and circular anchors). It does not estimate accuracy on real contracts, which are drafted with
far more variety. The obligation-type ablation is the most informative part: the classifier is trained on
two of the four wordings of every template and tested on the other two, and some templates avoid the
obvious keyword on purpose, which is where keyword rules fail. The expected dates are computed in the
generator with its own simpler arithmetic, but they follow the same written rules, and business days use the
same holiday module (which is tested separately against published OPM dates).

## Synthetic contracts

`contract-dates generate` writes contracts and a `.truth.json` next to each. Five types, each with several
wording templates, number styles (`30`, `thirty`, `thirty (30)`), date styles (long, ordinal, day-month,
numeric US or EU, ISO) and anchor chains (Effective Date, then Commencement or Services Start or Delivery
Date, then the term end). Traps are mixed in at random:

- conflicting words and figures, `thirty (60)`
- an obligation tied to an anchor that is never defined (`the Acceptance Date`)
- a circular definition (`"Possession Date" means ... after the Access Date. "Access Date" means the
  Possession Date.`)
- business-day counts across Thanksgiving, Christmas, New Year's, July 4 and Memorial Day
- an Effective Date of February 29, 2028, and month-end start dates
- a next-business-day convention clause

All parties are fictional (`Example Holdings LLC`, `Sample Bakery Inc.`) and all addresses are on
`example.com`. The `.docx` writer uses real Word list numbering, so the reader's numbering support is
exercised too.

## Project layout

```text
src/contract_dates/
  readers.py    docx (zip + numbering.xml), pdf, txt, md -> paragraphs
  clauses.py    paragraphs -> clauses (label, heading, text), sentence splitting
  numbers.py    number words, "thirty (30)", ordinals, conflicts
  dateparse.py  absolute dates
  holidays.py   US federal holidays by rule, business-day calendar
  datemath.py   month-end clamp, business days, explanations
  anchors.py    anchor definitions, dependency graph, cycles, resolution
  extract.py    deadline patterns, recurring series, renewal, the Result object
  classify.py   keyword rules + naive Bayes on TF-IDF
  parties.py    who must act
  outputs.py    CSV, JSON, ICS
  report.py     HTML report with inline SVG
  synth.py      synthetic contract generator with ground truth
  evaluate.py   scoring, ablation, robustness
  cli.py        extract, calendar, explain, generate, eval
```

Tests: `pytest` (about 100 tests: date formats, number words and conflicts, month-end and Feb 29 rules,
holidays against OPM dates, business days, anchors and cycles, renewal series, parties, the classifier on
held-out wordings, ICS validity, docx/md/pdf reading, the CLI, determinism). Lint: `ruff check .`.

## Limits

- English only, and US conventions by default (US federal holidays, month-day order).
- The patterns were written alongside the generator's templates. Real drafting is more varied: dates
  stated in tables or exhibits, "the later of" and "the earlier of", cross-references ("the date set out in
  Schedule 2"), conditions and amendments are not handled.
- No OCR: a scanned PDF without a text layer is rejected. Hyphenated line breaks are joined, which can leave
  a stray hyphen in a word that was split only for typesetting.
- Recurring series start at the Commencement or Effective Date unless the sentence names another start;
  "during the Term" is not used to stop a series early, the horizon is.
- Event-based deadlines (after an invoice, a request, termination) are listed but cannot be dated.
- Not legal advice. The output is a starting point for a calendar; always verify each date against the
  signed contract and any amendments.

## License

MIT, see [LICENSE](LICENSE).
