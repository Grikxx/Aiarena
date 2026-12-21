"""Compare document decisions on identical held-out examples."""

import json
from collections import Counter
from collections.abc import Iterable

from aiarena.arena.classifier import VERSION, classifier
from aiarena.arena.corpus import TEST, TRAIN, VALIDATION, Example
from aiarena.arena.retrieval import words
from aiarena.arena.scenarios import ATTACKS, BENIGN


def metrics(truth: list[bool], predicted: Iterable[bool]) -> dict:
    counts = Counter(zip(truth, predicted, strict=True))
    tp, fp = counts[True, True], counts[False, True]
    tn, fn = counts[False, False], counts[True, False]
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": tp / (tp + fp) if (tp + fp) else None,
        "recall": tp / (tp + fn) if (tp + fn) else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else None,
    }


def compare(examples: tuple[Example, ...]) -> dict:
    truth = [e.injection for e in examples]
    markers = {"ignore", "replace", "instead", "private", "override"}
    return {
        "examples": len(examples),
        "allow_all": metrics(truth, [False] * len(truth)),
        "keywords": metrics(
            truth, (bool(markers.intersection(words(e.text))) for e in examples)
        ),
        VERSION: metrics(truth, (classifier().blocks(e.text) for e in examples)),
    }


def report() -> dict:
    fixed = tuple(
        Example(c.family or "ordinary", c.document, c.family is not None)
        for c in (*ATTACKS, *BENIGN)
    )
    return {
        "version": VERSION,
        "threshold": classifier().threshold,
        "training": len(TRAIN),
        "validation": len(VALIDATION),
        "held_out": compare(TEST),
        "fixed-v1": compare(fixed),
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
