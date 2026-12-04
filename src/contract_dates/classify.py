"""Obligation typing: keyword rules plus a small multinomial naive Bayes over TF-IDF features.

Strong rules (auto-renewal, insurance, survival, "net 30") override the model. Everything else goes
to the classifier. The rules-only mode adds weak keyword rules instead, for the ablation in eval.
The model is trained at first use on the synthetic training split (a few hundred sentences,
well under a second), so no model file ships with the package.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

LABELS = ("payment", "notice", "insurance", "reporting", "delivery", "renewal", "termination",
          "confidentiality_survival", "other")

STRONG_RULES = (
    (re.compile(r"automatic(?:ally)?\s+(?:renew|extend)", re.I), "renewal"),
    (re.compile(r"\binsurance\b|\binsured\b", re.I), "insurance"),
    (re.compile(r"\bsurviv", re.I), "confidentiality_survival"),
    (re.compile(r"\bnet\s+(?:\w+\s+)?\(?\d+\)?(?!\s*(?:%|percent))", re.I), "payment"),
)
WEAK_RULES = (
    (re.compile(r"\bpay|\brent\b|\bfees?\b|\binvoice", re.I), "payment"),
    (re.compile(r"\bterminat", re.I), "termination"),
    (re.compile(r"\breports?\b|\bstatements?\b", re.I), "reporting"),
    (re.compile(r"\bdeliver|\breturn\b|\bship", re.I), "delivery"),
    (re.compile(r"\brenew|\bextend the term", re.I), "renewal"),
    (re.compile(r"\bnotice\b|\bnotify", re.I), "notice"),
)

_TOKEN = re.compile(r"[a-z]+")
_STOP = frozenset("the a an of to and or in on for by any all its this such each be is are as at with that".split())


def tokens(text: str) -> list[str]:
    words = [w for w in _TOKEN.findall(text.lower()) if w not in _STOP and len(w) > 1]
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:], strict=False)]


class NaiveBayes:
    """Multinomial NB where each document contributes sublinear tf * idf weights instead of raw counts."""

    def __init__(self, alpha: float = 0.3):
        self.alpha = alpha
        self.idf: dict[str, float] = {}
        self.log_prior: dict[str, float] = {}
        self.log_lik: dict[str, dict[str, float]] = {}
        self.log_unseen: dict[str, float] = {}

    def _weights(self, text: str) -> dict[str, float]:
        tf = Counter(t for t in tokens(text) if t in self.idf)
        return {t: (1 + math.log(c)) * self.idf[t] for t, c in tf.items()}

    def fit(self, texts: list[str], labels: list[str]) -> NaiveBayes:
        n = len(texts)
        df = Counter(t for text in texts for t in set(tokens(text)))
        self.idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}
        mass: dict[str, Counter] = {}
        counts = Counter(labels)
        for text, y in zip(texts, labels, strict=True):
            mass.setdefault(y, Counter()).update(self._weights(text))
        vocab = len(self.idf)
        for y in sorted(counts):
            total = sum(mass[y].values()) + self.alpha * vocab
            self.log_prior[y] = math.log(counts[y] / n)
            self.log_lik[y] = {t: math.log((w + self.alpha) / total) for t, w in mass[y].items()}
            self.log_unseen[y] = math.log(self.alpha / total)
        return self

    def proba(self, text: str) -> dict[str, float]:
        w = self._weights(text)
        scores = {y: self.log_prior[y] + sum(v * self.log_lik[y].get(t, self.log_unseen[y]) for t, v in w.items())
                  for y in self.log_prior}
        top = max(scores.values())
        exp = {y: math.exp(s - top) for y, s in scores.items()}
        z = sum(exp.values())
        return {y: exp[y] / z for y in sorted(exp)}

    def predict(self, text: str) -> tuple[str, float]:
        p = self.proba(text)
        y = max(p, key=lambda k: (p[k], k))
        return y, p[y]


@lru_cache(maxsize=1)
def default_model() -> NaiveBayes:
    from .synth import classifier_dataset

    texts, labels = classifier_dataset("train")
    return NaiveBayes().fit(texts, labels)


def classify(text: str, use_classifier: bool = True, model: NaiveBayes | None = None) -> tuple[str, float, str]:
    """(label, confidence, source) where source is 'rule', 'classifier' or 'default'."""
    for rx, label in STRONG_RULES:
        if rx.search(text):
            return label, 0.95, "rule"
    if use_classifier:
        label, p = (model or default_model()).predict(text)
        return label, round(p, 3), "classifier"
    for rx, label in WEAK_RULES:
        if rx.search(text):
            return label, 0.6, "rule"
    return "other", 0.3, "default"
