"""完整推演不读取真实后缀，参考热度与跨场复核分开计分。"""

from collections import Counter
from contextlib import closing

import pytest

from assessment import full_draft
from assessment.cohorts import cohorts, connect
from assessment.contrasts import states
from assessment.scenarios import occupied


def test_full_draft_checks_every_move_and_supplies_no_hidden_continuation():
    with closing(connect()) as db:
        b = cohorts(db, "development")[0]
        scenario = full_draft.Simulation.from_batch(db, b)
        g, _, used = next(row for row in states(db, b) if row[0].number == 3)
    assert len(used[0]) >= 10 and len(used[1]) >= 10
    for policy in ("hot", "rollout", "uct"):
        args = (scenario, used, (policy, "partners"), 31, 12, 4)
        path, picks = full_draft.play(*args)
        assert full_draft.play(*args) == (path, picks)
        assert len(path) == len(set(path)) == 20 and len(occupied(path)) >= 20
        assert all(len(side) == 5 and not set(side) & prior for side, prior in zip(picks, used))
        assert full_draft.validate(scenario, used, path) == picks
        with pytest.raises(ValueError, match="跨局"):
            full_draft.validate(scenario, ((), {path[0]}), path)
        with pytest.raises(ValueError, match="重复"):
            full_draft.validate(scenario, used, (path[0], *path))
    with pytest.raises(ValueError, match="仍有"):
        full_draft.play(scenario, used, ("hot", "hot"), 1, selector=lambda *args: None)


def test_other_series_label_cannot_select_moves_and_same_starts_are_deduplicated(monkeypatch):
    with closing(connect()) as db:
        batch = cohorts(db, "finals")[0]
        known = list(states(db, batch))
        finished = []
        real = full_draft.draft
        seen = []

        def labels(source, game_id):
            assert finished
            seen.append(game_id)
            return real(source, game_id)

        def check(worker, works):
            for item in works:
                assert len(item) == 5
                sim, used, seed, _, _ = item
                assert isinstance(sim, full_draft.Simulation)
                assert batch.target[0].match not in seed
                assert all(isinstance(p, frozenset) for p in used)
                yield worker(item)
            finished.append(True)

        monkeypatch.setattr(full_draft, "draft", labels)
        rows, total = full_draft.run_window(db, batch, 6, 3, 8, check)
        assert len(set(seen)) == len(batch.target) == 35 and len(rows) == 70
        assert 0 < total <= len(batch.target) - 7
        for row in rows:
            assert row["peer_games"] == sum(g.match != row["match"] for g, _, _ in known)
            if row["opponent"] == "hot":
                assert row["hot"]["reference"] == row["hot"]["other_series"] == 0


def test_partial_paths_do_not_receive_an_artificial_zero_and_mirrors_share_a_unit():
    path = tuple(str(i) for i in range(20))
    trials = {("hot", 0, "uct"): (path, (("1",), ("2",))),
              ("hot", 1, "uct"): (path, (("3",), ("1",)))}
    freq = Counter({"1": 6, "2": 4, "3": 2})
    peers = Counter({"1": 4, "2": 2, "3": 4})
    assert full_draft.score(trials, "hot", "uct", freq, peers, 4) == {
        "completed": 2, "reference": 3, "other_series": 0.25,
    }
    assert full_draft.score(trials, "hot", "uct", freq, peers, 0)["other_series"] is None
    trials["hot", 0, "uct"] = ((), ((), ()))
    assert full_draft.score(trials, "hot", "uct", freq, peers, 4) == {
        "completed": 1, "reference": None, "other_series": None,
    }


def test_seeds_are_averaged_before_series_and_windows():
    def row(value, match="match"):
        return {"match": match, "window": "one",
                **{p: {"completed": 2, "reference": value, "other_series": value}
                   for p in full_draft.CHALLENGERS}}

    combined = full_draft.repeat_rows([[row(1)], [row(3)]])
    assert combined[0]["uct"] == {"completed": 4, "reference": 2, "other_series": 2}
    report = full_draft.summary(combined)
    assert report["uct"]["reference"]["n"] == report["uct"]["reference_windows"]["windows"] == 1
    assert report["uct"]["reference_windows"]["ci95"] is None
    with pytest.raises(ValueError, match="局面不一致"):
        full_draft.repeat_rows([[row(1)], [row(1, "different")]])
