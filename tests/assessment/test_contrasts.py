"""同一批英雄的交换只改变归属，不得改变全局 BP 约束或利用目标标签。"""

import sqlite3
from contextlib import closing
from itertools import islice

from assessment.cohorts import cohorts, connect
from assessment.contrasts import alternatives, lane_reference, states


def test_swaps_preserve_the_ten_and_avoid_previous_picks():
    picks = (tuple("abcde"), tuple("fghij"))
    options = list(alternatives(picks, ({"f", "g"}, {"e"})))
    assert len(options) == 12
    for left, right, (blue, red) in options:
        assert set(blue + red) == set("abcdefghij")
        assert right in blue and left in red
        assert "e" in blue and {"f", "g"} <= set(red)


def test_current_global_usage_belongs_to_team_across_swaps():
    with closing(connect()) as db:
        group, = cohorts(db, "finals")
        first = list(islice(states(db, group), 5))
        records = {}
        for game, draft, used in first:
            for i, team in enumerate((game.blue, game.red)):
                assert records.setdefault(team, set()) <= used[i]
                records[team].update(draft.picks[i])
        assert len(records) == 2


def test_target_roles_are_never_used_to_build_reference():
    with closing(connect()) as db, closing(sqlite3.connect(":memory:")) as copy:
        db.backup(copy)
        copy.row_factory = sqlite3.Row
        group = cohorts(db, "development")[0]
        copy.executemany("UPDATE lineups SET position_name=NULL WHERE game_id=?", [(g.id,) for g in group.target])
        assert lane_reference(copy, group) == lane_reference(db, group)
