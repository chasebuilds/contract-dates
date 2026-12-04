"""Who must act: "Tenant shall", "Licensee must", "Either party may", "payable by Customer"."""

from __future__ import annotations

import re

KNOWN_ROLES = (
    "Landlord", "Tenant", "Lessor", "Lessee", "Licensor", "Licensee", "Customer", "Provider", "Vendor",
    "Client", "Supplier", "Contractor", "Consultant", "Buyer", "Seller", "Company", "Recipient",
    "Discloser", "Disclosing Party", "Receiving Party", "Subscriber", "Owner", "Borrower", "Lender",
)
GROUP = {"either party": "Either party", "each party": "Each party", "both parties": "Both parties",
         "neither party": "Neither party", "the parties": "Both parties"}
MODAL = (r"shall|must|will|may|agrees\s+to|agree\s+to|is\s+required\s+to|are\s+required\s+to|covenants\s+to"
         r"|gives|provides|delivers|notifies|elects|fails|has\s+the\s+right|shall\s+have")
_ENTITY = re.compile(
    r"\b(?:LLC|L\.L\.C\.|Inc\.?|Corp\.?|Corporation|Co\.|Company|Ltd\.?|LP|LLP|PLLC|limited liability|corporation)\b")
_ROLE_DEF = re.compile(r"\(\s*(?:the\s+)?[\"“](?P<r>[A-Z][A-Za-z]+(?:\s[A-Z][A-Za-z]+)?)[\"”]\s*\)")


def find_roles(text: str) -> list[str]:
    """Party roles: the known list plus any ("Role") defined right after a company name."""
    roles = set(KNOWN_ROLES)
    for m in _ROLE_DEF.finditer(text):
        r = m.group("r")
        if r.endswith(("Date", "Day", "Agreement", "Lease", "Term", "Period")):
            continue
        if _ENTITY.search(text[max(0, m.start() - 90):m.start()]):
            roles.add(r)
    return sorted(roles, key=len, reverse=True)


def detect_party(sentence: str, span_start: int, roles: list[str]) -> str | None:
    """The actor for a deadline at span_start: the nearest subject before it, else the first after."""
    role_alt = "|".join(re.escape(r) for r in roles)
    subj = re.compile(
        rf"\b(?P<who>either party|each party|both parties|neither party|the parties|{role_alt})(?:['’]s)?"
        rf"(?:\s*\([^)]*\))?\s+(?:obligations?\s+\w+\s+)?(?:{MODAL})\b", re.I)
    hits = [(m.start(), m.group("who")) for m in subj.finditer(sentence)]
    if not hits:
        hits = [(m.start(), m.group(1)) for m in re.finditer(rf"\bby\s+({role_alt})\b", sentence)]
    if not hits:
        poss = re.search(rf"\b({role_alt})['’]s\s+(?:\w+\s+)?(?:obligations?|duty|duties)\b", sentence)
        hits = [(poss.start(), poss.group(1))] if poss else []
    if not hits:
        return None
    before = [h for h in hits if h[0] <= span_start]
    who = (before[-1] if before else hits[0])[1]
    low = who.lower()
    if low in GROUP:
        return GROUP[low]
    return next((r for r in roles if r.lower() == low), who)
