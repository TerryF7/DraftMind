"""合成矩阵、第三局可见比分、同局多题和跨场测量边界。"""

from collections import Counter
from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment import series_risk as risk
from assessment.cohorts import cohorts, connect
from assessment.full_draft import Simulation


def test_column_best_can_depend_on_the_scenario_and_minimum_regret_need_not_be_zero():
    matrix = {"a": (6, 0), "b": (4, 4), "c": (0, 7)}
    assert risk.regrets(matrix) == {"a": 7, "b": 3, "c": 6}
    assert risk.select(risk.regrets(matrix), {"a": 0, "b": 1, "c": 2}) == "b"
    assert risk.regrets({"a": (-1, -3), "b": (-1, -1)}) == {"a": 2, "b": 0}
    with pytest.raises(ValueError):
        risk.regrets({"a": (1, 2), "b": (2,)})
    with pytest.raises(ValueError, match="多个候选"):
        risk.regrets({"a": (0,)})


def test_only_past_winners_and_real_teams_can_determine_earliest_end(monkeypatch):
    played = [SimpleNamespace(id=i, number=i, match="m", blue=("a" if i % 2 else "b"),
                              red=("b" if i % 2 else "a")) for i in range(1, 6)]
    b = SimpleNamespace(target=played)
    # 连续两局蓝方胜，换边后实际为 1 比 1。若误读第三局或以后将触发 KeyError。
    monkeypatch.setattr(risk, "won", lambda _, gid: {1: 1, 2: 1}[gid])
    assert risk.third_games(None, b) == {3: 4}
    monkeypatch.setattr(risk, "won", lambda _, gid: {1: 1, 2: 0}[gid])
    assert risk.third_games(None, b) == {3: 3}
    with pytest.raises(ValueError, match="前两局"):
        risk.third_games(None, SimpleNamespace(target=played[1:]))


def test_payoffs_use_the_actual_end_prefix_and_both_side_assignments():
    left = ((("a",), ("b",)), (("c",), ("d",)))
    right = left[::-1]
    weights = Counter({"a": 2, "b": 3, "c": 4, "d": 1, "first": 6})
    paths = {"first": (left, right)}
    assert risk.payoffs(paths, 3, weights, 3)["first"] == (6, 4, 6, 6, 8, 6)
    assert risk.payoffs(paths, 3, weights, 4)["first"] == (4, 6, 8, 6)
    with pytest.raises(ValueError, match="完整"):
        risk.payoffs(paths, 2, weights, 3)


def test_score_guard_and_unknown_peer_labels_cannot_change_the_choice(monkeypatch):
    with closing(connect()) as db:
        b = cohorts(db, "finals")[0]
        sim = Simulation.from_batch(db, b)
        weights = dict(zip(sim.arena.ids, sim.arena.weights))
        q = next(risk.opportunities(db, b, sim))
        forecast = risk.decision(sim, q, weights)
        assert set(forecast) == set(q.board.choices)
        base = risk.comparison(sim, q, forecast, weights, Counter(), 0)
        alt = risk.comparison(sim, q, forecast, weights, Counter(weights), 1)
        assert base[2] == {} and base[1] == alt[1] == alt[2]
        assert base[0].items() <= alt[0].items()
        assert base[0]["planned"] >= 0 and base[0]["loss_now"] >= 0
        monkeypatch.setattr(risk, "third_games", lambda *args: {})
        with pytest.raises(ValueError, match="比分条件"):
            next(risk.opportunities(db, b, sim))


def test_series_units_and_position_averages_are_not_inflated():
    def observation(game, score):
        return {"match": "m", "window": "w", "game": game, "changed": 1, "gain": score}
    values = risk.summary([observation("a", 0), observation("a", 2), observation("b", 5)])
    assert values["slots"] == 3 and values["games"] == 2
    assert values["gain"] == {"mean": 3, "n": 2, "series": 1, "ci95": None}
    assert values["peer_gain"]["mean"] is None
