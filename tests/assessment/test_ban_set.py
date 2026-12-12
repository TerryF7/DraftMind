"""枚举小集合核对归一化、未知英雄罚分和赛前状态。"""

import math
from contextlib import closing
from itertools import combinations

import pytest

from assessment import ban_set as study
from assessment.cohorts import cohorts, connect
from assessment.contrasts import states


def test_fixed_size_law_matches_exhaustive_enumeration_and_is_order_independent():
    weights = {str(h): h / (11 - h) for h in range(1, 9)}
    for k in (1, 3, 5, 8):
        law = study.distribution(weights, k)
        all_sets = {s: math.prod(weights[h] for h in s) for s in combinations(weights, k)}
        assert law.normalizer == pytest.approx(sum(all_sets.values()))
        for h in weights:
            p = sum(v for s, v in all_sets.items() if h in s) / sum(all_sets.values())
            assert law.inclusion[h] == pytest.approx(p)
        assert sum(law.inclusion.values()) == pytest.approx(k)
    seen = list(weights)[:5]
    law = study.distribution(weights)
    assert study.loss(law, seen) == study.loss(law, seen[::-1])
    assert study.loss(law, seen)[1] == pytest.approx(-math.log(math.prod(weights[h] for h in seen)/law.normalizer))
    for wrong in ({}, {"a": 1}, {**weights, "a": 0}, {**weights, "b": math.inf}):
        with pytest.raises(ValueError):
            study.distribution(wrong)


def test_unknown_heroes_are_never_omitted_from_brier():
    law = study.distribution(dict.fromkeys("abcde", 1))
    assert study.loss(law, "abcde") == (0, 0)
    assert study.loss(law, "abcdX") == (0.4, None)
    assert study.loss(law, "vwxyz") == (2, None)
    with pytest.raises(ValueError):
        study.loss(law, "abcda")


def test_history_is_by_team_and_only_the_previous_games_change_ban_propensity():
    with closing(connect()) as db:
        b = cohorts(db, "development")[0]
        before, now = list(states(db, b))[:2]
        g, action, _ = before
        tasks = list(study.examples(db, b))
        for game, side, pred, actual in tasks[:2]:
            assert game.number == 2 and game.match == g.match and now[0] == game
            assert actual == now[1].bans[side]
            assert not set(pred["own"].weights) & now[2][1-side]
            last_camp = (g.blue, g.red).index((game.blue, game.red)[side])
            for h, w in pred["frequency"].weights.items():
                assert pred["own"].weights[h] == w * (2 if h in action.bans[last_camp] else 1)
                assert pred["opposite"].weights[h] == w * (2 if h in action.bans[1-last_camp] else 1)


def test_observations_and_complete_support_are_counted_separately():
    with closing(connect()) as db:
        scores = study.evaluate(db, "development")
    x = scores["overall"]
    assert x["games"] == 97 and x["sides"] == 194
    assert x["brier"]["gain"]["series"] == 32 and x["brier"]["gain_windows"]["windows"] == 7
    assert x["brier"]["gain"]["n"] == 194
    assert x["log_loss"]["gain"]["n"] == sum(r["missed"] == 0 for r in scores["sides"]) == 181
