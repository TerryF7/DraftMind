"""验证目标赛果不能影响预测，替补评分独立于同名对手。"""

from contextlib import closing
import sqlite3

from assessment.cohorts import cohorts, connect
from assessment.outcomes import Rating, predict
from assessment.records import Side


def test_opposing_teams_do_not_share_nicknames():
    names = frozenset("abcde")
    blue, red = Side("team1", "S", names), Side("team2", "S", names)
    strength = Rating()
    strength.update(blue, red, 0.5)
    assert strength.player["team1", "a"] > 0 > strength.player["team2", "a"]
    assert strength.group["S"] == 0


def test_target_results_and_actual_lanes_do_not_affect_forecasts():
    with closing(connect()) as db, closing(sqlite3.connect(":memory:")) as copy:
        group = cohorts(db, "development")[0]
        before = predict(db, group)
        db.backup(copy)
        copy.row_factory = sqlite3.Row
        for game in group.target:
            copy.execute("UPDATE games SET win_camp=3-win_camp WHERE game_id=?", (game.id,))
            copy.execute("UPDATE lineups SET position_name=NULL WHERE game_id=?", (game.id,))
        assert before == predict(copy, group)
