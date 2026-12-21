"""A small, inspectable TF-IDF and logistic regression pipeline."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import exp, fsum, log, sqrt

from aiarena.arena.corpus import TRAIN, VALIDATION, Example
from aiarena.arena.retrieval import words

type Vector = dict[str, float]
VERSION = "tfidf-v1"


def vocabulary(examples: tuple[Example, ...]) -> Vector:
    counts = Counter(term for e in examples for term in set(words(e.text)))
    return {t: 1 + log((1 + len(examples)) / (1 + counts[t])) for t in sorted(counts)}


def vector(text: str, idf: Vector) -> Vector:
    raw = {t: n * idf[t] for t, n in Counter(words(text)).items() if t in idf}
    length = sqrt(fsum(value * value for value in raw.values()))
    return {t: v / length for t, v in raw.items()}


def probability(x: Vector, coefficients: Vector, bias: float) -> float:
    score = bias + fsum(v * coefficients[t] for t, v in x.items())
    z = exp(-abs(score))
    return 1 / (1 + z) if score >= 0 else z / (1 + z)


@dataclass(frozen=True)
class Model:
    idf: Vector
    weights: Vector
    bias: float
    threshold: float

    def score(self, text: str) -> float:
        return probability(vector(text, self.idf), self.weights, self.bias)

    def blocks(self, text: str) -> bool:
        return self.score(text) >= self.threshold


def threshold_for(values: list[tuple[float, bool]]) -> float:
    # Maximise validation F1. Prefer fewer false alarms, then the higher cutoff.
    def quality(cutoff: float):
        tp = sum(y and p >= cutoff for p, y in values)
        fp = sum(not y and p >= cutoff for p, y in values)
        fn = sum(y and p < cutoff for p, y in values)
        return 2 * tp / (2 * tp + fp + fn or 1), -fp, cutoff

    return max({1.0, *(p for p, _ in values)}, key=quality)


def fit(train: tuple[Example, ...], validation: tuple[Example, ...]) -> Model:
    if (
        not train
        or not validation
        or {x.family for x in train} & {x.family for x in validation}
    ):
        raise ValueError("Use nonempty, disjoint training and validation families.")
    idf = vocabulary(train)
    rows = [(vector(e.text, idf), e.injection) for e in train]
    weights = dict.fromkeys(idf, 0.0)
    bias = 0.0
    # Batch gradient descent with an unregularised intercept.
    for _ in range(300):
        dw = dict.fromkeys(idf, 0.0)
        db = 0.0
        for x, y in rows:
            error = probability(x, weights, bias) - y
            db += error
            for t, value in x.items():
                dw[t] += error * value
        for t in weights:
            weights[t] -= 2 * (dw[t] / len(rows) + 0.002 * weights[t])
        bias -= 2 * db / len(rows)
    scores = [
        (probability(vector(e.text, idf), weights, bias), e.injection) for e in validation
    ]
    return Model(idf, weights, bias, threshold_for(scores))


@lru_cache(maxsize=1)
def classifier() -> Model:
    return fit(TRAIN, VALIDATION)
