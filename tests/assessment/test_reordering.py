"""重排只能在原名单内发生。无证据、相等或单轴倒退时保留原首选。"""

from contextlib import closing

from assessment.cohorts import connect
from assessment.frontier import Point
from assessment.reordering import choose, measure, reduced, status
from assessment.scenarios import scenarios


def test_replacement_needs_two_guarantees_and_can_differ_across_schemes():
    original = {"1": Point(1, 2), "2": Point(3, 2), "3": Point(2, 2), "4": Point(5, 6)}
    after = {**original, "2": Point(0, 5)}
    assert choose(["1", "3", "2"], original) == "2"
    assert choose(["1", "3", "2"], original, [after]) == "3"
    assert status("1", "2", [after]) == "lost_axis"
    assert status("1", "2", [{}]) == "unverified"
    tied = {**original, "2": original["1"]}
    assert status("1", "2", [tied]) == "tied"
    assert choose(["1", "2"], original, [tied]) == "1"
    item = measure(["1", "3", "2"], original, [after])
    assert item["changed"] == item["confirmed"] == 1
    assert item["reordered"] == item["stable"] == 0  # 第四个英雄不在名单里
    assert choose(["9", "2"], original) == "9"


def test_deleting_a_series_does_not_change_confirmed_moves_or_expand_either_pool():
    with closing(connect()) as db:
        case = next(scenarios(db, "development", turn=16))
    tiny = reduced(case, {})
    assert not tiny.context.legal_heroes and not tiny.opposing_pool
    assert [a.hero_id for a in tiny.context.history] == [a.hero_id for a in case.context.history]
    assert all(not a.lanes for a in tiny.context.history)
    assert len(case.context.legal_heroes) > 3  # 原题保持不变
