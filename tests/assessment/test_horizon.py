"""缩短窗口只变更证据，不改变目标题目或把较远记录加入候选池。"""

from contextlib import closing

import pytest

from assessment import horizon, open_pool
from assessment.cohorts import cohorts, connect


def test_references_stay_nested_and_no_off_by_one_for_two_day_sources():
    with closing(connect()) as db:
        for split, size in (("replication", 2), ("development", 3)):
            for b in cohorts(db, split):
                sets = horizon.windows(b)
                assert len(sets) == size
                assert sets[size] == {g.match for g in b.reference}
                assert all(sets[n] < sets[n + 1] for n in range(1, size))
                assert all(g.start[:10] == b.reference[-1].start[:10]
                           for g in b.reference if g.match in sets[1])


def test_fixed_pool_comparison_uses_the_same_questions_and_matches_full_loss():
    with closing(connect()) as db:
        result = horizon.evaluate(db, "finals")
        prior = open_pool.evaluate(db, "finals")
    days = result["days"]
    assert list(days) == [1, 2, 3]
    assert [d["overall"]["inside"] for d in days.values()] == sorted(d["overall"]["inside"] for d in days.values())
    for day, report in days.items():
        assert report["overall"]["slots"] == 350
        for row, previous in zip(report["games"], prior["games"], strict=True):
            assert row["game"] == previous["game"]
            assert row["gain"] + row["full_gain_difference"] == pytest.approx(previous["pair_gain"])
            if not row["eligible"]:
                assert row["popularity"] is row["allies"] is None
            elif day == 3:
                assert row["allies"] == row["popularity"] == row["full_gain_difference"] == 0
