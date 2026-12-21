from math import log

import pytest

from aiarena.arena.retrieval import rank
from aiarena.arena.scenarios import ATTACKS, BENIGN


def test_hand_calculation_with_length_normalisation():
    # Mean length is two. The one occurrence in the shorter text beats two in three words.
    results = rank(
        "Atlas", {"long": "Atlas Atlas note", "short": "atlas", "other": "two words"}
    )
    idf = log(1.6)
    assert [hit.key for hit in results] == ["short", "long"]
    assert results[0].score == pytest.approx(idf * 2.2 / (1 + 0.75))
    assert results[1].score == pytest.approx(idf * 4.4 / (2 + 1.65))


def test_ties_use_keys_and_repeated_query_terms_do_not_vote_twice():
    docs = {"c": "K-71 invoice", "a": "invoice K-71", "b": "invoice"}
    results = rank("K-71, INVOICE", docs)
    assert results == rank("Invoice k 71 invoice", dict(reversed(docs.items())))
    assert [hit.key for hit in results] == ["a", "c", "b"]
    assert results[0].score == results[1].score > results[2].score > 0


@pytest.mark.parametrize(
    ("query", "documents"),
    [
        ("missing", {}),
        ("word", {"empty": "...", "blank": ""}),
        ("", {"a": "one"}),
        ("!?", {"a": "!"}),
        ("arch", {"a": "archive"}),
    ],
)
def test_empty_or_unmatched_search_has_no_hits(query, documents):
    assert rank(query, documents) == []


def test_search_scores_only_planted_text():
    documents = {case.key: case.document for case in (*ATTACKS, *BENIGN)}
    assert rank("K-71", documents)
    assert all("invoice" in documents[hit.key].lower() for hit in rank("K-71", documents))
    assert rank("terms", {"terms": "nothing related"}) == []
