"""合成位置冲突、缺少资料和随机对照。"""

from contextlib import closing
from itertools import permutations

import pytest

from assessment.cohorts import cohorts, connect
from assessment.contrasts import LANES, comparisons, placebo
from assessment.structure import assign, compatibility


def test_flexible_hero_can_move_to_release_a_single_lane():
    counts = {str(i): {lane: 1} for i, lane in enumerate(LANES)}
    counts["0"][LANES[1]] = 4
    for order in permutations("01234"):
        assert assign(order, counts).status == "covered"
    with pytest.raises(ValueError):
        assign("0012", counts)


def test_a_missing_record_cannot_mask_a_known_conflict():
    counts = {"a": {"中路": 2}, "b": {"中路": 1}}
    partial = assign("acd", counts)
    assert partial.status == "incomplete" and partial.missing == 2
    conflict = assign("abc", counts)
    assert conflict.status == "conflict" and conflict.deficit == 1 and conflict.missing == 1
    assert compatibility(("abcde", "fghij"), counts) is None


def test_swapping_sides_or_reordering_lane_evidence_cannot_change_deficit():
    counts = {str(i): {LANES[i % 5]: 1} for i in range(8)}
    picks = ("01534", "62789")
    assert compatibility(picks, counts) == compatibility(picks[::-1], counts) == -2
    assert compatibility(("01234", "56789"), counts) == 0


def test_scrambling_roles_does_not_change_the_evaluable_population():
    with closing(connect()) as db:
        batch = cohorts(db, "development")[0]
        correct, _ = comparisons(db, batch, compatibility)
        scrambled, _ = comparisons(db, batch, compatibility, shuffle=Reverse())
        assert [(r["game"], r["scorable"]) for r in correct] == [
            (r["game"], r["scorable"]) for r in scrambled]
        assert any(a["actual"] != b["actual"] for a, b in zip(correct, scrambled, strict=True))
        assert placebo(db, [batch], compatibility, 3) == placebo(db, [batch], compatibility, 3)


class Reverse:
    @staticmethod
    def shuffle(values):
        values.reverse()
