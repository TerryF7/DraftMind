"""末三手采用双方各自的跨局禁选范围，并验证最坏回复。"""

from contextlib import closing

from assessment.cohorts import cohorts, connect
from assessment.contrasts import states
from assessment.endgame import responses
from assessment.scenarios import occupied, scenarios


def test_blue_replies_respect_red_first_pick_and_shared_forms():
    red = {"1": {"2", "3"}, "4": {"2", "583", "6"}}
    blue = {"1": {"2"}, "2": {"1", "3", "581"}, "3": {"2"}, "581": {"2"}}
    outcomes = responses(red, blue)
    assert outcomes["1"].replies == 2 and outcomes["1"].worst == 0
    assert outcomes["4"].replies == 3 and outcomes["4"].worst == 1
    assert responses({"581": {"3"}}, {"582": {"2"}, "2": {"582"}}) == {}


def test_pre_pick_blue_pool_uses_its_own_previous_games():
    with closing(connect()) as db:
        cases = list(scenarios(db, "development", turn=17))
        usage = {g.id: used for batch in cohorts(db, "development") for g, _, used in states(db, batch)}
        differences = 0
        for case in cases:
            ctx = case.context
            assert ctx.turn == 17 and ctx.side == "red" and ctx.kind == "pick"
            taken = occupied([a.hero_id for a in ctx.history])
            blue = {h.id for h in case.opposing_pool}
            red = set(case.frequency)
            before = usage[case.game.id]
            assert not blue & (taken | before[0])
            assert not red & (taken | before[1])
            assert red - blue <= before[0] and blue - red <= before[1]
            differences += int(red != blue)
        assert differences > 0
