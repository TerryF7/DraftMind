"""末禁只衡量直接删除的分路可行组合，不推断对手一定会选择。"""

from contextlib import closing
from itertools import combinations

import pytest

from assessment.cohorts import connect
from assessment.continuations import pairs
from assessment.denial import choices, experiments, grade, pressure
from assessment.responses import Reply


def test_marginal_pressure_agrees_with_direct_counting():
    # 合成例中有三对组合，a 与其他三名英雄各配成一对。
    degree = {"a": 3, "b": 1, "c": 1, "d": 1, "e": 0}
    assert pressure(degree, "a") == (1, 1)
    assert pressure(degree, "b") == (1 / 3, 1 / 3)
    assert pressure(degree, "e") == pressure(degree, None) == (0, 0)
    with pytest.raises(ValueError):
        pressure(degree, "unknown")


def test_all_candidate_mean_and_failure_denominator():
    with closing(connect()) as db:
        tasks, _ = experiments(db, "development")
    for task in tasks[:3]:
        context = task.case.context
        degrees = choices(context)
        valid = pairs(context, "red")
        combinations_before = {(a, b) for a, b in combinations(valid, 2) if b in valid[a]}
        assert len(combinations_before) == sum(degrees.values()) / 2
        for hero, n in degrees.items():
            assert sum(hero in pair for pair in combinations_before) == n
        zero = grade(task, Reply(status="timeout", ids=[], ms=25000))
        assert zero["pressure"] == 0 and zero["pressure_if_valid"] is None
        assert sum(pressure(degrees, h)[0] for h in degrees) / len(degrees) == pytest.approx(zero["uniform"])
