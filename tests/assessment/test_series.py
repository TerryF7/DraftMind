"""多局改选、条件换边与不完整路径。"""

from collections import Counter
from contextlib import closing

import pytest

from assessment import series
from assessment.cohorts import cohorts, connect
from assessment.full_draft import Simulation
from data.kpl_dataset.release.bp_history import blocked_by_pick


def example():
    with closing(connect()) as db:
        b = cohorts(db, "finals")[0]
        sim = Simulation.from_batch(db, b)
        case = next(x for x in series.interventions(db, b, sim) if x.game.number == 1)
    return sim, case


def test_spend_is_team_specific_and_keeps_no_bans():
    used = series.spend(frozenset(), ("581", "1"))
    assert used == blocked_by_pick("582") | {"1"}
    with pytest.raises(ValueError, match="重复"):
        series.spend(used, ("582",))
    with pytest.raises(ValueError, match="重复"):
        series.spend(frozenset(), ("581", "582"))


def test_intervention_changes_only_one_resource_and_regenerates_following_games(monkeypatch):
    sim, case = example()
    log = []
    play = series.play

    def record(game, pools, policies, seed):
        moves, picked = play(game, pools, policies, seed)
        log.append((pools, policies, moves, picked))
        return moves, picked

    monkeypatch.setattr(series, "play", record)
    assert case.hot != case.saved and case.planned_gain > 0
    for first in (case.hot, case.saved):
        log.clear()
        result = series.continuation(sim, case, first, 1, "partners")
        assert len(log) == 4
        previous = [set(case.used[0]) | set(blocked_by_pick(first)), set(case.used[1])]
        for step, (pools, policies, path, picked) in enumerate(log):
            own = (1 + step) % 2
            assert len(path) == 20 and policies[own] == "hot" and policies[1 - own] == "partners"
            for team, side in enumerate((own, 1 - own)):
                assert previous[team] == pools[side]
                assert not previous[team].intersection(picked[side])
                assert result[team][step] == picked[side]
                for h in picked[side]:
                    previous[team].update(blocked_by_pick(h))


def test_peer_counts_never_control_replies_and_failed_paths_have_no_score(monkeypatch):
    sim, case = example()
    left = series.contrast(sim, case, "hot", Counter(), 5)
    right = series.contrast(sim, case, "hot", Counter({case.hot: 5}), 5)
    assert left["completed"] == right["completed"] == 4 and left["other_series"] == 0
    assert all(left[k] == right[k] for k in left if k != "other_series")
    assert left["total"] == left["current"] + left["later"]
    monkeypatch.setattr(series, "play", lambda *args: ((), ((), ())))
    assert series.contrast(sim, case, "hot", Counter(), 5) == {"completed": 0}

def test_lookahead_never_accepts_an_opening_loss_or_hidden_peer_data(monkeypatch):
    from assessment import lookahead
    from dataclasses import replace

    _, case = example()
    base = replace(case, saved=case.hot)
    fake = {base.hot: (0, 0), "A": (-1, 9), "B": (0, 1), "C": (1, 1), "D": None}
    monkeypatch.setattr(lookahead, "preview", lambda _, x: fake[x.saved])
    assert lookahead.choose(None, base, [base.hot, "A", "D"])[0] == base
    selected, change = lookahead.choose(None, base, [base.hot, "A", "B", "C", "D"])
    assert selected.saved == "C" and change == (1, 1)


def test_lookahead_keeps_non_interventions_in_all_slots():
    from assessment.lookahead import evaluate

    with closing(connect()) as db:
        study = evaluate(db, "finals")["overall"]
    assert study["slots"] == 272 and study["ties"] == 29 and study["changed"] == 3
    assert study["all"]["other_series"]["n"] == 30
    assert study["on_change"]["other_series"]["n"] == 3
