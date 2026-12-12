"""双方可见的已用英雄不同，Ban 和 Pick 对多形态的封锁范围也不同。"""

from contextlib import closing

from assessment.cohorts import cohorts, connect
from assessment.contrasts import states
from assessment.exchange import alternatives
from assessment.scenarios import occupied, scenarios


def test_ban_only_removes_one_form_and_pick_closes_all_forms():
    red = {"581": {"2"}, "2": {"581", "582"}, "582": {"2"}}
    blue = {"581": {"3"}, "582": {"4"}, "3": {"581", "4"}, "4": {"582", "3"}}
    ban, pick = (alternatives(red, blue, turn) for turn in (16, 17))
    assert len(ban["581"].keep) == 2 and len(ban["581"].deny) == 1
    assert len(pick["581"].deny) == 2 and pick["581"].keep == {"2"}
    assert ban["2"].deny == {("2", "581"), ("2", "582")} and not pick["2"].deny


def test_final_ban_and_next_pick_use_separate_pools():
    with closing(connect()) as db:
        boards = list(scenarios(db, "development", turn=16))
        usage = {g.id: used for b in cohorts(db, "development") for g, _, used in states(db, b)}
    assert len(boards) == 129
    differs = False
    for c in boards:
        seen = occupied([a.hero_id for a in c.context.history])
        blue, red = {h.id for h in c.opposing_pool}, set(c.frequency)
        prior = usage[c.game.id]
        assert not (blue & (seen | prior[0]) or red & (seen | prior[1]))
        assert red - blue <= prior[0] and blue - red <= prior[1]
        differs |= red != blue
    assert differs
