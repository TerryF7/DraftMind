"""局号和系列赛约束应在置换后保持，删去一场时应连同分路证据一起移除。"""

from collections import Counter, defaultdict
from contextlib import closing
from random import Random

import pytest

from assessment.cohorts import cohorts, connect
from assessment.masking import masks
from assessment.records import appearances, draft
from assessment.robustness import evaluate, permute, prepare
from data.kpl_dataset.release.bp_history import blocked_by_pick


def test_shuffle_keeps_round_side_and_lane_and_per_team_depletion():
    rng = Random(7)
    with closing(connect()) as db:
        for b in cohorts(db):
            control = prepare(db, b)
            changed = permute(control, rng)
            before, after = Counter(), Counter()
            used = defaultdict(set)
            for game, heroes in zip(b.reference, changed, strict=True):
                bans = draft(db, game.id).bans
                assert len(set(heroes)) == len({blocked_by_pick(h) for h in heroes}) == 10
                assert not set(heroes) & set(bans[0] + bans[1])
                if len(bans[0] + bans[1]) < 10:
                    assert heroes == [r[1] for r in appearances(db, game.id)]
                for camp, team in enumerate((game.blue, game.red)):
                    assert not used[game.match, team].intersection(bans[1 - camp])
                for (side, h, _, lane), new in zip(appearances(db, game.id), heroes, strict=True):
                    key = (game.number, side, lane)
                    before[key, h] += 1
                    after[key, new] += 1
                    team = game.blue if side == 1 else game.red
                    assert new not in used[game.match, team]
                    used[game.match, team].update(blocked_by_pick(new))
            assert before == after


def test_delete_rebuilds_options_without_admitting_other_matches():
    with closing(connect()) as db:
        b = cohorts(db, "development")[0]
        with pytest.raises(ValueError, match="窗口外"):
            list(masks(db, b, include={b.target[0].match}))
        a = list(masks(db, b))
        z = list(masks(db, b, include={b.reference[0].match}))
        assert len(a) == len(z) and sum(q.reason is None for q in a) > sum(q.reason is None for q in z)
        report = evaluate(db, "finals", 2)
        assert report["draws"] == 2 and 0 < report["moved"] < 1
        assert 0 < report["overall"]["permanent"] < report["overall"]["initial"]
