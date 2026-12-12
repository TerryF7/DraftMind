"""移除双方时按系列赛划分，等量对照不能再移除当前双方。"""

from contextlib import closing

import pytest

from assessment import open_pool
from assessment.cohorts import cohorts, connect
from assessment.cold_start import evaluate, omissions


def test_omission_controls_match_both_games_and_series():
    with closing(connect()) as db:
        for batch in cohorts(db, "replication"):
            for game in batch.target:
                own, others = omissions(batch, game)
                for item in batch.reference:
                    assert (item.match in own) == bool({item.blue, item.red} & {game.blue, game.red})
                for other in others:
                    assert own.isdisjoint(other) and len(own) == len(other) > 0
                    assert sum(g.match in own for g in batch.reference) == sum(
                        g.match in other for g in batch.reference)


def test_full_gain_matches_all_slot_distribution_and_controls_do_not_inflate_counts():
    with closing(connect()) as db:
        result = evaluate(db, "finals")
        prior = open_pool.evaluate(db, "finals")
    rows = result["games"]
    for row, base in zip(rows, prior["games"], strict=True):
        assert row["game"] == base["game"]
        assert row["full"] == pytest.approx(base["pair_gain"], abs=1e-12)
        assert row["covered"] == base["inside"] and row["covered"] >= row["kept"]
        assert ("team_gap" in row) == bool(row["controls"])
    report = result["overall"]
    assert report["full"]["n"] == report["cold"]["n"] == 35
    assert 0 < report["team_gap"]["n"] == 35 - report["unmatched"] < 35
    assert report["cold_windows"]["windows"] == 1 and report["cold_windows"]["ci95"] is None
    assert report["other"]["n"] == report["cold_matched"]["n"] == report["team_gap"]["n"]
    assert len(result["by_window"]) == 1
