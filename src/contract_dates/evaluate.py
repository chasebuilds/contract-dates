"""Score the extractor against generated contracts with known answers."""

from __future__ import annotations

import re
import textwrap
from collections import Counter, defaultdict

from .classify import LABELS, classify, default_model
from .extract import Result, Settings, extract_text
from .synth import Contract, Gold, classifier_dataset, corpus

_STRAIGHT = str.maketrans({"“": '"', "”": '"', "’": "'"})


def perturb(text: str) -> str:
    """Typeset-looking copy: curly quotes and apostrophes, paragraphs hard-wrapped at 72 columns."""
    t = re.sub(r'"([^"\n]*)"', "“\\1”", text).replace("'", "’")
    return "\n\n".join("\n".join(textwrap.wrap(p, 72)) for p in t.split("\n\n"))


def robustness(contracts: list[Contract], model) -> dict:
    """Same contracts with curly quotes and hard line wraps; offsets survive because quotes map 1:1."""
    tp = fp = fn = ok = n = 0
    for c in contracts:
        res = extract_text(perturb(c.text()), c.kind, Settings(date_order=c.date_order), model=model)
        pairs, extra = match(res, c)
        fp += len(extra)
        for g, d in pairs:
            if d is None:
                fn += 1
                continue
            tp += 1
            if g.status == "resolved":
                n += 1
                ok += d.dates == g.dates
    P, R, F = _prf(tp, fp, fn)
    return {"precision": P, "recall": R, "f1": F, "exact_date_accuracy": ok / n if n else 0.0}


def match(result: Result, contract: Contract) -> tuple[list[tuple[Gold, object | None]], list]:
    """Pair each planted deadline with the extracted deadline whose span overlaps its phrase."""
    texts = {c.id: c.text.translate(_STRAIGHT) for c in result.clauses}
    used: set[str] = set()
    pairs = []
    for g in contract.gold:
        hit = None
        for d in result.deadlines:
            if d.id in used:
                continue
            t = texts[d.clause_id]
            s = t.find(g.sentence)
            if s < 0:
                continue
            p = t.find(g.phrase, s)
            if p >= 0 and d.start < p + len(g.phrase) and p < d.end:
                hit = d
                break
        if hit is not None:
            used.add(hit.id)
        pairs.append((g, hit))
    extra = [d for d in result.deadlines if d.id not in used]
    return pairs, extra


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def run(per_kind: int = 20, seed: int = 0, split: str = "test") -> dict:
    model = default_model()
    contracts = corpus(per_kind, seed, split)
    tp = fp = fn = 0
    date_ok = date_n = anchor_ok = anchor_n = status_ok = party_ok = 0
    type_ok = {"rules": 0, "rules+classifier": 0}
    confusion = {"rules": defaultdict(Counter), "rules+classifier": defaultdict(Counter)}
    traps: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_kind: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    misses: list[str] = []
    for c in contracts:
        res = extract_text(c.text(), f"{c.kind}-{c.seed}", Settings(date_order=c.date_order), model=model)
        pairs, extra = match(res, c)
        fp += len(extra)
        misses.extend(f"{c.kind}-{c.seed}: extra {d.text!r}" for d in extra[:2])
        cycle_found = bool(res.anchors.cycles)
        for g, d in pairs:
            if d is None:
                fn += 1
                misses.append(f"{c.kind}-{c.seed}: missed {g.phrase!r}")
                continue
            tp += 1
            status_ok += d.status == g.status
            party_ok += d.party == g.party
            for mode, use in (("rules", False), ("rules+classifier", True)):
                label = classify(d.sentence, use, model)[0]
                type_ok[mode] += label == g.type
                confusion[mode][g.type][label] += 1
            if g.status == "resolved":
                date_n += 1
                ok = d.dates == g.dates
                date_ok += ok
                by_kind[c.kind][0] += ok
                by_kind[c.kind][1] += 1
                if not ok:
                    misses.append(f"{c.kind}-{c.seed}: {g.phrase!r} expected {g.dates[:3]} got {d.dates[:3]}")
            if g.trap == "number-conflict":
                traps["number conflict flagged"][0] += d.status == "conflict"
                traps["number conflict flagged"][1] += 1
            elif g.trap == "undefined-anchor":
                traps["undefined anchor flagged"][0] += d.status == "unresolved"
                traps["undefined anchor flagged"][1] += 1
            elif g.trap == "cycle":
                traps["cycle detected"][0] += d.status == "unresolved" and cycle_found
                traps["cycle detected"][1] += 1
        for key, val in c.anchors.items():
            a = res.anchors.anchors.get(key)
            anchor_n += 1
            got = a.date.isoformat() if a and a.date and a.status == "resolved" else None
            anchor_ok += got == val
        for trap in ("feb29", "holiday-window", "month-end"):
            if trap in c.traps:
                for g, d in pairs:
                    if g.status == "resolved" and d is not None:
                        traps[f"exact dates, {trap} contracts"][0] += d.dates == g.dates
                        traps[f"exact dates, {trap} contracts"][1] += 1
    n_matched = tp
    P, R, F = _prf(tp, fp, fn)
    texts, labels = classifier_dataset("test", per_kind=40, seed=5000)
    held = sum(model.predict(t)[0] == y for t, y in zip(texts, labels, strict=True))
    held_rules = sum(classify(t, False)[0] == y for t, y in zip(texts, labels, strict=True))
    return {
        "contracts": len(contracts), "per_kind": per_kind, "seed": seed, "split": split,
        "gold_deadlines": tp + fn, "predicted": tp + fp,
        "precision": P, "recall": R, "f1": F,
        "status_accuracy": status_ok / n_matched if n_matched else 0.0,
        "exact_date_accuracy": date_ok / date_n if date_n else 0.0, "resolved_deadlines": date_n,
        "exact_date_by_kind": {k: v[0] / v[1] for k, v in sorted(by_kind.items())},
        "anchor_accuracy": anchor_ok / anchor_n if anchor_n else 0.0, "anchors": anchor_n,
        "party_accuracy": party_ok / n_matched if n_matched else 0.0,
        "type_accuracy": {k: v / n_matched if n_matched else 0.0 for k, v in type_ok.items()},
        "classifier_heldout": {"n": len(texts), "naive_bayes": held / len(texts),
                               "rules_only": held_rules / len(texts)},
        "confusion": {m: {y: dict(cnt) for y, cnt in conf.items()} for m, conf in confusion.items()},
        "traps": {k: {"ok": v[0], "n": v[1]} for k, v in sorted(traps.items())},
        "robustness": robustness(contracts, model),
        "misses": misses[:40],
    }


def to_markdown(r: dict) -> str:
    pct = lambda x: f"{100 * x:.1f}%"  # noqa: E731
    out = [
        "# Evaluation results",
        "",
        f"Corpus: {r['contracts']} synthetic contracts ({r['per_kind']} each of lease, SaaS, vendor services, NDA, "
        f"equipment rental), seed {r['seed']}, wording split `{r['split']}`. "
        f"{r['gold_deadlines']} planted deadlines, {r['resolved_deadlines']} with a fixed expected date.",
        "",
        "**Read this first.** The contracts are synthetic and one author wrote both the generator and the "
        "extractor, so these numbers show the extractor does what the generator's templates expect. They are "
        "not an estimate of accuracy on real contracts, which are drafted with far more variety.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Deadline extraction precision | {pct(r['precision'])} |",
        f"| Deadline extraction recall | {pct(r['recall'])} |",
        f"| Deadline extraction F1 | {pct(r['f1'])} |",
        f"| Status accuracy (resolved / event / conflict / unresolved) | {pct(r['status_accuracy'])} |",
        f"| Exact-date accuracy, resolved deadlines (whole series must match) | {pct(r['exact_date_accuracy'])} |",
        f"| Anchor date accuracy ({r['anchors']} anchors) | {pct(r['anchor_accuracy'])} |",
        f"| Party (who acts) accuracy | {pct(r['party_accuracy'])} |",
        f"| Obligation type accuracy, rules only | {pct(r['type_accuracy']['rules'])} |",
        f"| Obligation type accuracy, rules + classifier | {pct(r['type_accuracy']['rules+classifier'])} |",
        "",
        "## Ablation: obligation typing",
        "",
        "Rules only = strong rules (auto-renewal, insurance, survival, net N) then weak keyword rules, else `other`. "
        "Rules + classifier = the same strong rules, then a multinomial naive Bayes on TF-IDF features of the "
        "sentence. The classifier is trained on wordings 0 and 3 of every template; this corpus uses only "
        "wordings 1 and 2, so it never saw these sentence shapes. The keyword rules and the templates were "
        "written by the same author, and several templates avoid the obvious keyword on purpose (\"evidence of "
        "coverage\" instead of \"insurance\"); the size of the gap reflects that choice as much as the model.",
        "",
        "| Mode | Accuracy on extracted deadlines | Accuracy on held-out sentences |",
        "|---|---|---|",
        f"| Rules only | {pct(r['type_accuracy']['rules'])} | {pct(r['classifier_heldout']['rules_only'])} |",
        f"| Naive Bayes alone (no rules) | n/a | {pct(r['classifier_heldout']['naive_bayes'])} |",
        f"| Rules + classifier | {pct(r['type_accuracy']['rules+classifier'])} | n/a |",
        "",
        f"Held-out sentence set: {r['classifier_heldout']['n']} sentences from a different seed range.",
        "",
        "## Traps",
        "",
        "| Trap | Caught |",
        "|---|---|",
    ]
    for k, v in r["traps"].items():
        out.append(f"| {k} | {v['ok']} / {v['n']} |")
    out += ["", "## Exact-date accuracy by contract type", "", "| Type | Accuracy |", "|---|---|"]
    out += [f"| {k} | {pct(v)} |" for k, v in r["exact_date_by_kind"].items()]
    for mode in ("rules+classifier", "rules"):
        conf = r["confusion"][mode]
        labels = [y for y in LABELS if y in conf or any(y in row for row in conf.values())]
        short = {y: y.replace("confidentiality_survival", "surv.") for y in labels}
        out += ["", f"## Confusion matrix, {mode} (rows = truth, columns = predicted)", "",
                "| truth \\ pred | " + " | ".join(short[y] for y in labels) + " |",
                "|---|" + "---|" * len(labels)]
        for y in labels:
            row = conf.get(y, {})
            out.append(f"| {short[y]} | " + " | ".join(str(row.get(p, 0)) for p in labels) + " |")
    rb = r["robustness"]
    out += ["", "## Robustness: typeset copy", "",
            "The same corpus with curly quotes and apostrophes and every paragraph hard-wrapped at 72 columns "
            "(what text pulled from a PDF or an email often looks like).", "",
            "| Metric | Value |", "|---|---|",
            f"| Precision | {pct(rb['precision'])} |", f"| Recall | {pct(rb['recall'])} |",
            f"| Exact-date accuracy | {pct(rb['exact_date_accuracy'])} |"]
    if r["misses"]:
        out += ["", "## Misses (first 40)", ""] + [f"- {m}" for m in r["misses"]]
    else:
        out += ["", "## Misses", "", "None on this corpus."]
    out += ["", "Regenerate with `contract-dates eval --per-kind "
            f"{r['per_kind']} --seed {r['seed']} --markdown eval/results.md`.", ""]
    return "\n".join(out)
