"""未知选项保留质量，不按赛后实际英雄筛掉困难样本。"""

from contextlib import closing
from dataclasses import replace

import pytest

from assessment import open_pool
from assessment.cohorts import cohorts, connect
from assessment.conditional import from_games
from assessment.masking import Board


def test_unknown_category_and_nonempty_tail_remain_normalized():
    board = Board(None, 0, ("1", "2", "3", "4"), ("10", "11", "12", "13", "14"), ("5", "6"))
    counts = from_games([list("12345789") + ["10", "11"], list("126789") + ["10", "11", "12", "15"]])
    blocked = {*board.allies, *board.enemies, "7", "15"}
    predicted = open_pool.predict(board, blocked, counts, 0.84)
    for name, p in predicted.items():
        assert sum(p.values()) == pytest.approx(1)
        assert not set(p) & blocked and min(p.values()) > 0
        if name in ("lanes", "partners"):
            assert p["5"] + p["6"] == pytest.approx(0.84)
    assert predicted["lanes"]["8"] == predicted["partners"]["8"]
    report = open_pool.score(predicted, "99", counts.seen)
    assert report["other"] == 1 and report["pair_gain"] == 0
    assert report["lanes_other"] == report["partners_other"] > 0
    p = predicted["lanes"]
    assert report["lanes_brier"] == pytest.approx(sum((v - int(k == open_pool.OTHER)) ** 2 for k, v in p.items()))
    with pytest.raises(ValueError, match="目标"):
        open_pool.score(predicted, "7", counts.seen)
    with pytest.raises(ValueError, match="不可用"):
        open_pool.predict(board, blocked | {"5"}, counts, 0.84)
    empty = open_pool.predict(replace(board, choices=()), blocked, counts, 0.84)
    assert empty["lanes"] == empty["partners"] == empty["popularity"]


def test_fitting_omits_every_reference_series_and_never_reads_a_target(monkeypatch):
    with closing(connect()) as db:
        (batch,) = cohorts(db, "finals")
        source = open_pool.lane_reference
        reviewed = open_pool.reviewed
        seen, holdout = [], []

        def lanes(db, cohort, *, include):
            seen.append(include)
            return source(db, cohort, include=include)

        def held(db, games):
            holdout.append({g.match for g in games})
            return reviewed(db, games)

        monkeypatch.setattr(open_pool, "lane_reference", lanes)
        monkeypatch.setattr(open_pool, "reviewed", held)
        result = open_pool.fit_mass(db, batch)
    matches = {g.match for g in batch.reference}
    assert len(seen) == len(holdout) == len(matches) and set.union(*holdout) == matches
    for train, excluded in zip(seen, holdout, strict=True):
        assert len(excluded) == 1 and train == matches - excluded
    assert 0 < result["inside"] <= result["total"] and 0 < result["mass"] < 1


def test_every_game_contributes_exactly_ten_masks():
    with closing(connect()) as db:
        full = open_pool.evaluate(db, "finals")
    total = full["overall"]
    assert total["slots"] == 350 and 0 < total["other"] <= 350 - total["inside"]
    assert total["inside"] < total["pool"] < total["slots"]
    assert all(total[k]["n"] == 35 and total[k]["series"] == 8 for k in ("lane_gain", "pair_gain_brier"))
    assert all(g["slots"] == 10 for g in full["games"])
