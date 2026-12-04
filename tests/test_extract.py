from datetime import date

from contract_dates import Settings, extract_text
from contract_dates.parties import detect_party, find_roles

LEASE = """COMMERCIAL LEASE

This Lease is made as of March 1, 2027 (the "Effective Date") between Example Holdings LLC ("Landlord") and Sample Bakery Inc. ("Tenant").

1. Commencement. "Commencement Date" means the date that is thirty (30) days after the Effective Date.

2. Term. The initial term of this Lease shall be five (5) years commencing on the Commencement Date.

3. Insurance. Tenant shall deliver a certificate of insurance no later than ten (10) days prior to the Commencement Date.

4. Option. Tenant may extend the Term by giving written notice no later than 180 days prior to the expiration of the Initial Term.
"""


def ex(text, **kw):
    return extract_text(text, "t", Settings(**kw))


def by_text(r, frag):
    return next(d for d in r.deadlines if frag in d.text)


def test_anchor_chain_resolves():
    r = ex(LEASE)
    A = r.anchors.anchors
    assert A["effective date"].date == date(2027, 3, 1)
    assert A["commencement date"].date == date(2027, 3, 31)
    assert A["expiration date"].date == date(2032, 3, 30)  # 5 years from Mar 31, 2027, minus one day
    assert A["commencement date"].base == "effective date"
    assert ("expiration date", "commencement date") in r.anchors.edges()


def test_relative_deadlines_and_explanations():
    r = ex(LEASE)
    ins = by_text(r, "ten (10) days prior")
    assert ins.dates == ["2027-03-21"] and ins.obligation == "insurance" and ins.party == "Tenant"
    opt = by_text(r, "180 days prior")
    assert opt.date == "2031-10-02"
    joined = "\n".join(opt.steps)
    assert "Effective Date = 2027-03-01" in joined and "Expiration Date" in joined and "- 180 calendar days" in joined


def test_cycle_detected_and_dependents_unresolved():
    text = ('This Agreement is dated as of May 1, 2027 (the "Effective Date").\n\n'
            '1. Possession. "Possession Date" means the date that is ten days after the Access Date. '
            '"Access Date" means the Possession Date. Customer shall pay the setup fee no later than 15 days after '
            'the Possession Date.\n')
    r = ex(text)
    assert sorted(r.anchors.cycles[0]) == ["access date", "possession date"]
    assert r.anchors.anchors["possession date"].status == "cycle"
    d = by_text(r, "15 days after")
    assert d.status == "unresolved" and "circular" in d.issues[0]
    assert any(x["what"] == "cycle" for x in r.review())


def test_undefined_anchor_reported():
    text = ('This Agreement is dated as of May 1, 2027 (the "Effective Date").\n\n'
            '1. Setup. Vendor shall complete installation within 15 days after the Installation Date.\n\n'
            '2. Start. "Kickoff Date" means the date that is 5 days after the Launch Date.\n')
    r = ex(text)
    d = by_text(r, "Installation Date")
    assert d.status == "unresolved" and "never defined" in d.issues[0]
    assert "installation date" in r.anchors.missing and "launch date" in r.anchors.missing
    assert r.anchors.anchors["kickoff date"].status == "unresolved"


def test_number_conflict_flagged():
    r = ex('Dated March 1, 2027 (the "Effective Date"). Tenant shall pay the deposit within thirty (60) days after '
           "the Effective Date.")
    d = by_text(r, "thirty (60)")
    assert d.status == "conflict" and d.dates == ["2027-03-31"]
    assert "words say 30, figures say 60" in d.issues[0]


def test_auto_renewal_series():
    text = ('This Agreement is entered into as of January 15, 2027 (the "Effective Date").\n\n'
            '1. Term. The initial term shall be one (1) year commencing on the Effective Date.\n\n'
            "2. Renewal. This Agreement shall automatically renew for successive one (1) year terms unless either "
            "party gives notice at least 90 days prior to the end of the then-current term.\n\n"
            "3. Pricing. Provider shall give notice of any fee increase at least 60 days prior to the end of the "
            "then-current term.\n")
    r = ex(text, horizon_years=4)
    ren = by_text(r, "90 days")
    assert ren.kind == "renewal" and ren.party == "Either party" and ren.obligation == "renewal"
    assert ren.dates == ["2027-10-16", "2028-10-16", "2029-10-16", "2030-10-16"]
    price = by_text(r, "60 days")
    assert price.dates == ["2027-11-15", "2028-11-15", "2029-11-15", "2030-11-15"]
    assert price.party == "Provider"


def test_auto_renewal_with_business_day_notice_and_month_terms():
    text = ('Dated as of July 1, 2027 (the "Effective Date").\n\n'
            "1. Term. The initial term shall be six months commencing on the Effective Date.\n\n"
            "2. Renewal. This Agreement automatically renews for successive six (6) month periods unless Customer "
            "delivers notice not less than 10 business days before the expiration of the current term.\n")
    r = ex(text, horizon_years=1)
    d = r.deadlines[0]
    # Dec 31, 2027 - 10 business days skips Dec 24; Jun 30, 2028 - 10 skips Juneteenth (Mon Jun 19, 2028)
    assert d.dates[:2] == ["2027-12-16", "2028-06-15"]


def test_monthly_last_business_day_and_annual():
    text = ('Dated as of January 10, 2027 (the "Effective Date").\n\n'
            "1. Reports. Vendor shall deliver a report on the last business day of each month.\n\n"
            "2. Audit. Provider shall deliver its audit annually on February 29.\n")
    r = ex(text, horizon_years=2)
    rep = by_text(r, "last business day")
    assert rep.dates[:3] == ["2027-01-29", "2027-02-26", "2027-03-31"]
    assert "2027-12-30" in rep.dates and "2027-12-31" not in rep.dates
    audit = by_text(r, "annually")
    assert audit.dates == ["2027-02-28", "2028-02-29"]


def test_feb29_anniversary_and_period_ends():
    text = ('Dated as of February 29, 2028 (the "Effective Date").\n\n'
            "1. Certification. Recipient shall deliver a certificate on each anniversary of the Effective Date.\n\n"
            "2. Logs. Lessee shall send its maintenance log within 15 days after the end of each calendar quarter.\n")
    r = ex(text, horizon_years=4)
    cert = by_text(r, "anniversary")
    assert cert.dates == ["2029-02-28", "2030-02-28", "2031-02-28", "2032-02-29"]
    assert any("Feb 28" in s for s in cert.steps)
    logs = by_text(r, "calendar quarter")
    assert logs.dates[:3] == ["2028-04-15", "2028-07-15", "2028-10-15"]


def test_roll_forward_convention_only_when_contract_says_so():
    base = ('Dated as of June 20, 2027 (the "Effective Date").\n\n'
            "1. Pay. Customer shall pay the deposit within 14 days after the Effective Date.\n")
    rule = ("\n2. Business Days. If any date for performance falls on a day that is not a Business Day, such date "
            "shall be extended to the next succeeding Business Day.\n")
    assert ex(base).deadlines[0].dates == ["2027-07-04"]
    rolled = ex(base + rule)
    assert rolled.roll_forward and rolled.deadlines[0].dates == ["2027-07-06"]


def test_events_net_terms_and_absolute_dates():
    text = ('Dated as of 01/03/2027 (the "Effective Date").\n\n'
            "1. Fees. Customer shall pay each invoice net thirty (30).\n\n"
            "2. Data. Provider shall return Customer Data within 30 days after termination of this Agreement.\n\n"
            "3. Convenience. Either party may terminate this Agreement upon sixty (60) days' prior written notice.\n\n"
            "4. Delivery. Vendor shall deliver the units on or before 15/04/2027.\n")
    r = ex(text, date_order="EU")
    assert r.anchors.anchors["effective date"].date == date(2027, 3, 1)
    kinds = {d.text: (d.kind, d.status, d.obligation, d.party) for d in r.deadlines}
    assert kinds["net thirty (30)"] == ("event", "event", "payment", "Customer")
    assert kinds["within 30 days after termination of this Agreement"][:2] == ("event", "event")
    assert kinds["upon sixty (60) days' prior written notice"] == ("event", "event", "termination", "Either party")
    assert kinds["15/04/2027"][0] == "absolute"
    assert by_text(r, "15/04/2027").dates == ["2027-04-15"]


def test_term_with_stated_end_date_and_survival():
    text = ('Dated as of May 1, 2027 (the "Effective Date").\n\n'
            "1. Term. This Agreement shall expire on April 30, 2029.\n\n"
            "2. Survival. Recipient's obligations of confidentiality shall survive for three (3) years after the "
            "expiration of this Agreement.\n")
    r = ex(text)
    d = r.deadlines[0]
    assert d.dates == ["2032-04-30"] and d.obligation == "confidentiality_survival" and d.party == "Recipient"
    assert len(r.deadlines) == 1  # the stated expiry is an anchor, not a deadline


def test_party_detection():
    roles = find_roles('Example Holdings LLC ("Licensor") and Sample Studio LLC ("Licensee")')
    assert "Licensee" in roles and "Licensor" in roles
    assert detect_party("Licensee must pay the fee within 10 days.", 20, roles) == "Licensee"
    assert detect_party("Either party may terminate upon notice.", 30, roles) == "Either party"
    assert detect_party("Each party shall keep records for 3 years.", 30, roles) == "Each party"
    assert detect_party("Rent is payable by Tenant on the first day.", 30, roles) == "Tenant"
    assert detect_party("If Tenant fails to pay within 5 days, Landlord may charge a fee.", 60, roles) == "Landlord"
    assert detect_party("If any Rent is not received within 5 days, Tenant shall pay a late charge.", 25,
                        roles) == "Tenant"
    assert detect_party("The obligations survive for 3 years.", 10, roles) is None


def test_custom_role_from_preamble():
    r = ex('This Agreement is dated as of May 1, 2027 (the "Effective Date") between Example Holdings LLC '
           '("Sponsor") and Sample Studio LLC ("Venue"). Venue shall deliver the floor plan within ten (10) days '
           "after the Effective Date.")
    assert r.deadlines[0].party == "Venue"


def test_no_anchor_dates_means_no_series():
    r = ex("Tenant shall pay rent on the first day of each month.")
    assert r.deadlines[0].status == "unresolved"
    assert any("No anchor date" in i for i in r.issues)


def test_deterministic():
    a = ex(LEASE).to_dict()
    b = ex(LEASE).to_dict()
    assert a == b


def test_handwritten_example(tmp_path):
    from pathlib import Path

    from contract_dates import extract_file

    r = extract_file(Path(__file__).parent.parent / "examples" / "handwritten-office-lease.md")
    got = {d.id: (d.date, d.obligation, d.party, d.status) for d in r.deadlines}
    assert got["d01"] == ("2027-06-01", "payment", "Tenant", "resolved")  # series starts at Rent Commencement Date
    assert got["d03"] == ("2027-02-22", "insurance", "Tenant", "resolved")
    assert got["d05"] == ("2031-07-30", "renewal", "Tenant", "resolved")  # 62-month term, notice 9 months before
    assert got["d06"] == ("2032-05-30", "delivery", "Landlord", "resolved")
    assert r.anchors.anchors["expiration date"].date == date(2032, 4, 30)
    assert r.clauses[-1].title() == "6.1 Notices"


def test_hard_wrapped_text_keeps_sentences_together():
    text = ('This Agreement is dated as of May 1, 2027 (the "Effective Date").\n\n'
            "1. Payment. Customer shall pay the deposit no later than\n"
            "30 days after the Effective Date and the balance on the end of the then-\n"
            "current term.\n")
    r = ex(text)
    assert len(r.clauses) == 2
    assert r.deadlines[0].dates == ["2027-05-31"]
    assert "then-current" in r.clauses[1].text
