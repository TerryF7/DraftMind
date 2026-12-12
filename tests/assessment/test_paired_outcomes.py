"""同一场系列赛内，任一方更换一人或换边就不能配对。"""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

from assessment.cohorts import cohorts, connect
from assessment.paired_outcomes import compare, signal
from assessment.records import Side


def test_exact_players_and_sides_with_different_outcomes():
    a, b = Side("a", "S", frozenset("12345")), Side("b", "S", frozenset("67890"))
    changed = Side("a", "S", frozenset("12346"))
    data = [(SimpleNamespace(id=i), lineup, i) for i, lineup in enumerate([(a, b), (a, b), (changed, b), (b, a)])]
    result = compare(data, [0, 1, 0, 1])
    assert result["matched_games"] == 2 and result["discordant"] == 1
    assert result["preference"] == 1
    assert compare(data, [1, 1, 0, 0])["preference"] is None


def test_flipping_the_target_does_not_change_the_priority():
    with closing(connect()) as db, closing(sqlite3.connect(":memory:")) as copy:
        db.backup(copy)
        copy.row_factory = sqlite3.Row
        group = cohorts(db, "development")[0]
        copy.executemany("UPDATE games SET win_camp=3-win_camp WHERE game_id=?", [(g.id,) for g in group.target])
        assert signal(copy, group) == signal(db, group)
