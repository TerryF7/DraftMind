"""合成局面有互不支配、等价或能无损替代的选项。"""

from contextlib import closing

from assessment.cohorts import connect
from assessment.frontier import Point, dominates, gaps, points, score
from assessment.responses import Reply
from assessment.scenarios import scenarios
from assessment.exchange import graphs


def test_two_gaps_need_not_have_the_same_witness():
    choices = {"1": Point(4, 4), "2": Point(3, 7), "3": Point(3, 4), "4": Point(3, 4)}
    assert gaps(choices.values(), choices["3"]) == (1, 3)
    assert not dominates(choices["1"], choices["2"])
    assert not dominates(choices["3"], choices["4"])
    assert dominates(choices["1"], choices["3"])
    assert not any(p.held == 4 and p.denied == 7 for p in choices.values())
    assert score(choices, Reply(status="ok", ids=["3", "1", "2"], ms=4))["better_listed"] == 1
    assert score(choices, Reply(status="ok", ids=["9", "2", "3"], ms=4))["viable"] == 0
    assert score(choices, Reply(status="invalid", ids=[], ms=1)) == {"delivered": 0, "valid": 0}


def test_frontier_matches_exhaustive_pair_comparisons():
    with closing(connect()) as db:
        for turn in (16, 17):
            counted = 0
            for c in scenarios(db, "development", turn=turn):
                table = points(*graphs(c), turn)
                if not table:
                    continue
                counted += 1
                for point in table.values():
                    efficient = not any(dominates(other, point) for other in table.values())
                    assert (gaps(table.values(), point) == (0, 0)) == efficient
                if counted == 5:
                    break
            assert counted == 5
