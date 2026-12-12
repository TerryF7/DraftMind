"""能以往局消耗和当前操作类型解出的模拟反转题。"""

from contextlib import closing

from assessment.cohorts import connect
from assessment.reversal import first_pair, shortcuts, winner
from assessment.frontier import Point
from assessment.scenarios import scenarios


def test_incomparable_pair_has_no_single_correct_answer():
    assert winner({"a": Point(1, 2), "b": Point(2, 1)}, ("a", "b")) is None


def test_switching_a_single_form_is_solvable_without_search():
    with closing(connect()) as db:
        items = [p for c in scenarios(db, "development", 16) if (p := first_pair(c))]
    assert items
    for pair, cases in items:
        assert len(cases) == 4 and set(h for _, _, h in cases) == set(pair)
        assert shortcuts(pair, cases) == {"fixed": 0, "fresh": 0, "turn_and_usage": 1}
