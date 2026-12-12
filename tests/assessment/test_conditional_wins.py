"""合成条件胜负组与无信息组。"""

from contextlib import closing
import math

import pytest

from assessment.cohorts import connect
from assessment.conditional_wins import conditional, evaluate


def test_group_strength_cancels_and_deterministic_totals_give_no_comparison():
    a = conditional([0.0, 0.0, math.log(2)], [0, 0, 1])
    b = conditional([1000.0, 1000.0, 1000 + math.log(2)], [0, 0, 1])
    assert a == pytest.approx(b)
    assert a["loss"] == pytest.approx(math.log(2)) and a["gain"] == pytest.approx(math.log(1.5))
    assert a["preference"] == 1
    assert conditional([0, 1], [1, 0])["gain"] < 0
    assert conditional([0, 0], [0, 1])["gain"] == 0
    assert conditional([1, 2], [0, 0]) is None


def test_same_squad_pairs_reproduce_the_previous_sample():
    with closing(connect()) as db:
        out = evaluate(db)
    assert out["overall"]["gain"]["n"] == 20 and out["overall"]["pairs"] == 43
    assert out["games"] == 129 and out["fully_observed"]["blocks"] <= out["overall"]["blocks"]
