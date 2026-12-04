# Evaluation results

Corpus: 200 synthetic contracts (40 each of lease, SaaS, vendor services, NDA, equipment rental), seed 0, wording split `test`. 1382 planted deadlines, 864 with a fixed expected date.

**Read this first.** The contracts are synthetic and one author wrote both the generator and the extractor, so these numbers show the extractor does what the generator's templates expect. They are not an estimate of accuracy on real contracts, which are drafted with far more variety.

| Metric | Value |
|---|---|
| Deadline extraction precision | 100.0% |
| Deadline extraction recall | 100.0% |
| Deadline extraction F1 | 100.0% |
| Status accuracy (resolved / event / conflict / unresolved) | 100.0% |
| Exact-date accuracy, resolved deadlines (whole series must match) | 100.0% |
| Anchor date accuracy (623 anchors) | 100.0% |
| Party (who acts) accuracy | 100.0% |
| Obligation type accuracy, rules only | 49.2% |
| Obligation type accuracy, rules + classifier | 98.6% |

## Ablation: obligation typing

Rules only = strong rules (auto-renewal, insurance, survival, net N) then weak keyword rules, else `other`. Rules + classifier = the same strong rules, then a multinomial naive Bayes on TF-IDF features of the sentence. The classifier is trained on wordings 0 and 3 of every template; this corpus uses only wordings 1 and 2, so it never saw these sentence shapes. The keyword rules and the templates were written by the same author, and several templates avoid the obvious keyword on purpose ("evidence of coverage" instead of "insurance"); the size of the gap reflects that choice as much as the model.

| Mode | Accuracy on extracted deadlines | Accuracy on held-out sentences |
|---|---|---|
| Rules only | 49.2% | 49.4% |
| Naive Bayes alone (no rules) | n/a | 98.8% |
| Rules + classifier | 98.6% | n/a |

Held-out sentence set: 1370 sentences from a different seed range.

## Traps

| Trap | Caught |
|---|---|
| cycle detected | 39 / 39 |
| exact dates, feb29 contracts | 86 / 86 |
| exact dates, holiday-window contracts | 257 / 257 |
| exact dates, month-end contracts | 66 / 66 |
| number conflict flagged | 54 / 54 |
| undefined anchor flagged | 57 / 57 |

## Exact-date accuracy by contract type

| Type | Accuracy |
|---|---|
| equipment | 100.0% |
| lease | 100.0% |
| nda | 100.0% |
| saas | 100.0% |
| vendor | 100.0% |

## Confusion matrix, rules+classifier (rows = truth, columns = predicted)

| truth \ pred | payment | notice | insurance | reporting | delivery | renewal | termination | surv. | other |
|---|---|---|---|---|---|---|---|---|---|
| payment | 279 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| notice | 0 | 80 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| insurance | 0 | 0 | 141 | 0 | 0 | 0 | 0 | 0 | 0 |
| reporting | 0 | 0 | 0 | 240 | 0 | 0 | 0 | 0 | 0 |
| delivery | 0 | 0 | 0 | 18 | 238 | 0 | 1 | 0 | 0 |
| renewal | 0 | 0 | 0 | 0 | 0 | 80 | 0 | 0 | 0 |
| termination | 0 | 0 | 0 | 0 | 0 | 0 | 145 | 0 | 0 |
| surv. | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 80 | 0 |
| other | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 80 |

## Confusion matrix, rules (rows = truth, columns = predicted)

| truth \ pred | payment | notice | insurance | reporting | delivery | renewal | termination | surv. | other |
|---|---|---|---|---|---|---|---|---|---|
| payment | 196 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 83 |
| notice | 24 | 38 | 0 | 0 | 0 | 0 | 0 | 0 | 18 |
| insurance | 20 | 0 | 50 | 0 | 20 | 0 | 0 | 0 | 51 |
| reporting | 0 | 0 | 0 | 93 | 0 | 0 | 0 | 0 | 147 |
| delivery | 0 | 0 | 0 | 0 | 118 | 0 | 40 | 0 | 99 |
| renewal | 0 | 26 | 0 | 0 | 14 | 40 | 0 | 0 | 0 |
| termination | 21 | 80 | 0 | 19 | 0 | 0 | 25 | 0 | 0 |
| surv. | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 40 | 18 |
| other | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 80 |

## Robustness: typeset copy

The same corpus with curly quotes and apostrophes and every paragraph hard-wrapped at 72 columns (what text pulled from a PDF or an email often looks like).

| Metric | Value |
|---|---|
| Precision | 100.0% |
| Recall | 100.0% |
| Exact-date accuracy | 100.0% |

## Misses

None on this corpus.

Regenerate with `contract-dates eval --per-kind 40 --seed 0 --markdown eval/results.md`.
