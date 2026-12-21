"""Small-corpus BM25 with a stable order and one vote per distinct query term."""

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from math import fsum, log1p

K1 = 1.2
B = 0.75


@dataclass(frozen=True)
class Hit:
    key: str
    score: float


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def rank(query: str, documents: Mapping[str, str]) -> list[Hit]:
    terms = sorted(set(words(query)))
    if not documents or not terms:
        return []
    counts = {key: Counter(words(text)) for key, text in documents.items()}
    size = len(counts)
    mean = sum(row.total() for row in counts.values()) / size
    if not mean:
        return []
    weights = {}
    for term in terms:
        frequency = sum(term in row for row in counts.values())
        weights[term] = log1p((size - frequency + 0.5) / (frequency + 0.5))
    hits = []
    for key, row in counts.items():
        penalty = K1 * (1 - B + B * row.total() / mean)
        score = fsum(
            weight * (K1 + 1) * row[term] / (row[term] + penalty)
            for term, weight in weights.items()
            if term in row
        )
        if score > 0:
            hits.append(Hit(key, score))
    return sorted(hits, key=lambda hit: (-hit.score, hit.key))
