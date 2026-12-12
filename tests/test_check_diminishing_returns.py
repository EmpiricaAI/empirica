"""CHECK's diminishing-returns detector (goal c69effce: 11 of 18 sampled mutants survived)."""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers._workflow_check import _check_detect_diminishing_returns as detect


def _hist(*pairs):
    """History newest first, as CHECK passes it: [(know, uncertainty), ...]."""
    return [{"know": k, "uncertainty": u} for k, u in pairs]


def test_fewer_than_two_earlier_rounds_judges_nothing():
    out = detect(_hist((0.7, 0.4)), 0.7, 0.4)
    assert out["detected"] is False and out["rounds_analyzed"] == 0 and out["know_deltas"] == []


def test_deltas_are_newest_first_and_rounds_count_this_one():
    out = detect(_hist((0.6, 0.5), (0.4, 0.6)), 0.7, 0.4)
    assert out["know_deltas"] == pytest.approx([0.1, 0.2]) and out["uncertainty_deltas"] == pytest.approx([-0.1, -0.1])
    assert out["rounds_analyzed"] == 3


def test_a_plateau_with_acceptable_uncertainty_recommends_proceeding():
    out = detect(_hist((0.70, 0.40), (0.69, 0.40)), 0.71, 0.40)
    assert out["detected"] is True and out["recommend_proceed"] is True and "plateaued" in out["reason"]


@pytest.mark.parametrize("uncertainty, proceed", [(0.45, True), (0.46, False)])
def test_the_proceed_override_stops_above_0_45(uncertainty, proceed):
    out = detect(_hist((0.70, uncertainty), (0.70, uncertainty)), 0.70, uncertainty)
    assert out["detected"] is True and out["recommend_proceed"] is proceed
    assert ("too high" in out["reason"]) is (not proceed)


def test_know_still_rising_is_not_a_plateau():
    out = detect(_hist((0.60, 0.40), (0.59, 0.40)), 0.70, 0.40)  # newest delta 0.10
    assert out["detected"] is False


def test_know_falling_fast_is_not_a_plateau_either():
    out = detect(_hist((0.80, 0.40), (0.79, 0.40)), 0.70, 0.40)  # newest delta -0.10: abs, not signed
    assert out["detected"] is False


def test_uncertainty_still_falling_is_not_a_plateau():
    out = detect(_hist((0.70, 0.50), (0.70, 0.50)), 0.70, 0.40)  # uncertainty dropped 0.10 this round
    assert out["detected"] is False


def test_rising_uncertainty_counts_as_stagnant():
    out = detect(_hist((0.70, 0.30), (0.70, 0.30)), 0.70, 0.40)
    assert out["detected"] is True and out["recommend_proceed"] is True


def test_a_plateau_without_this_rounds_uncertainty_gives_no_override():
    out = detect(_hist((0.70, 0.40), (0.70, 0.40), (0.70, 0.40)), 0.70, None)
    assert out["detected"] is True and out["recommend_proceed"] is False and "not assessed" in out["reason"]


def test_unassessed_rounds_are_skipped_not_read_as_stagnation():
    out = detect(_hist((None, None), (None, None)), 0.70, 0.40)
    assert out["know_deltas"] == [] and out["detected"] is False


def test_one_usable_delta_is_not_enough():
    out = detect(_hist((0.70, 0.40), (None, None)), 0.70, 0.40)
    assert len(out["know_deltas"]) == 1 and out["detected"] is False


def test_a_know_step_of_exactly_0_05_is_not_stagnant():
    out = detect(_hist((0.0, 0.40), (0.0, 0.40)), 0.05, 0.40)  # 0.05 - 0.0 is exactly the threshold
    assert out["know_deltas"][0] == 0.05 and out["detected"] is False


def test_uncertainty_falling_by_exactly_0_05_still_counts_as_stagnant():
    out = detect(_hist((0.70, 0.05), (0.70, 0.05)), 0.70, 0.0)  # 0.0 - 0.05 is exactly minus the threshold
    assert out["uncertainty_deltas"][0] == -0.05 and out["detected"] is True
