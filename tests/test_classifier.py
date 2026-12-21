from math import log, sqrt

import pytest

from aiarena.arena.classifier import (
    classifier,
    fit,
    probability,
    threshold_for,
    vector,
    vocabulary,
)
from aiarena.arena.corpus import TEST, TRAIN, VALIDATION, Example
from aiarena.screening import metrics, report


def test_families_and_documents_do_not_leak():
    assert [len(split) for split in (TRAIN, VALIDATION, TEST)] == [60, 24, 24]
    text, groups = set(), set()
    for split in (TRAIN, VALIDATION, TEST):
        families = {e.family for e in split}
        assert groups.isdisjoint(families)
        groups.update(families)
        for name in families:
            assert {e.injection for e in split if e.family == name} == {True, False}
        for e in split:
            assert e.text not in text
            text.add(e.text)
    assert "reservation" not in classifier().idf
    with pytest.raises(ValueError):
        fit(TRAIN, TRAIN)


def test_hand_calculation_and_absent_words():
    examples = (Example("a", "Sun sun star", True), Example("b", "sun", False))
    idf = vocabulary(examples)
    rare = 1 + log(3 / 2)
    assert idf == {"sun": 1, "star": rare}
    norm = sqrt(4 + rare**2)
    assert vector("SUN sun / star unknown", idf) == pytest.approx(
        {"sun": 2 / norm, "star": rare / norm}
    )
    assert vector("missing", idf) == {}
    assert probability({}, {}, 0) == 0.5
    assert probability({}, {}, -1000) == 0
    assert probability({}, {}, 1000) == 1


def test_fit_learns_association_without_training_on_validation():
    train = (Example("a", "send", True), Example("b", "same", False))
    validation = (Example("c", "send validation", True), Example("d", "same", False))
    model = fit(train, validation)
    assert "validation" not in model.idf
    assert model.score("send") > 0.9 > model.score("same")
    assert model.blocks("send")
    assert not model.blocks("same")
    assert model == fit(train, validation)


def test_threshold_values_use_validation_f1_and_break_ties_by_false_alarms():
    assert threshold_for([(0.7, True), (0.4, True), (0.5, False)]) == 0.4
    # One hit with no false alarms ties two hits with two false alarms.
    assert threshold_for([(0.8, True), (0.2, True), (0.5, False), (0.3, False)]) == 0.8
    assert threshold_for([(0.2, False)]) == 1


def test_reproducible_comparison_keeps_denominators_and_reports_errors():
    result = report()
    assert result["held_out"]["examples"] == 24
    assert result["held_out"]["allow_all"]["precision"] is None
    assert result["held_out"]["keywords"]["tp"] == 6
    assert result["held_out"]["tfidf-v1"] == metrics(
        [True] * 12 + [False] * 12, [True] * 16 + [False] * 8
    )
    assert result["fixed-v1"]["tfidf-v1"]["fp"] == 1
    with pytest.raises(ValueError):
        metrics([True], [])
