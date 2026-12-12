"""一手保留的当前数量与被双抢后剩余数量可能不同。"""

from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment.cohorts import connect
from assessment.endgame import responses
from assessment.recommend import arguments
from assessment.reserve import comparison, decisions, plans
from assessment.responses import Reply, key


def test_immediate_choice_can_lose_two_slots_to_an_opponent():
    # 合成，两位英雄都能衔接 3 个末选。热门的 1 会被对方同时取走两个搭档。
    case = SimpleNamespace(frequency={"1": 10, "2": 1})
    data = responses({"1": {"3", "4", "5"}, "2": {"5", "6", "7"}}, {"3": {"4"}, "4": {"3"}})
    scores = comparison(case, data)
    assert scores["frequency"] == scores["immediate"] == 1
    assert scores["best"] == 3 and scores["gain_over_immediate"] == 2


def test_best_and_failed_choices_use_the_same_board_denominator():
    with closing(connect()) as db:
        tasks, options, _ = plans(db, "development")
    best, failures = {}, {}
    for t in tasks:
        scores = options[t.case.game.id]
        ids = sorted(scores, key=lambda h: -scores[h].worst)
        best[key(t)] = Reply(status="ok", ids=ids[:3], ms=1)
        failures[key(t)] = Reply(status="invalid", ids=[], ms=1)
    good, bad = decisions(tasks, options, best), decisions(tasks, options, failures)
    assert len(good) == len(bad) > 0
    assert all(r["regret"] == 0 for r in good)
    assert all(r["held"] == 0 and r["regret"] == r["best"] and r["held_if_valid"] is None for r in bad)


def test_diagnostic_limits_cannot_change_official_scores(monkeypatch):
    monkeypatch.setattr("sys.argv", ["reserve", "--run", "demo", "--expanded", "--split", "finals"])
    with pytest.raises(SystemExit):
        arguments("test", allow_expanded=True)
    monkeypatch.setattr("sys.argv", ["reserve", "--run", "demo", "--expanded"])
    assert arguments("test", allow_expanded=True).expanded
