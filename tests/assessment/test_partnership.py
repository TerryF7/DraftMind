"""热度相同时的真实共现及保持分路、阵营和英雄边际的置换。"""

import random
from collections import Counter
from contextlib import closing

from assessment.cohorts import cohorts, connect
from assessment.partnership import Pairs, _shuffle, build


def test_equal_marginal_popularity_need_not_mean_equal_partnerships():
    # 合成历史中 a、b 各出现两次，只有这两人曾在同一队。
    pairs = Pairs(Counter("aabbccdd"), Counter({frozenset("ab"): 1}))
    assert pairs(("ab", "cd"), ()) == (8, 1)
    assert pairs(("ac", "bd"), ()) == (8, 0)
    assert pairs(("dc", "ba"), ()) == (8, 1)


def test_shuffled_references_preserve_slots_and_hero_counts():
    games = [list("abc"), list("def"), list("gah")]
    strata = {"blue": [(0, 0), (1, 0), (2, 0)], "red": [(0, 1), (1, 1), (2, 1)]}
    _shuffle(games, strata, random.Random(9))
    assert [x[2] for x in games] == list("cfh")
    assert sorted(x[0] for x in games) == list("adg")
    assert sorted(x[1] for x in games) == list("abe")
    assert all(len(set(row)) == 3 for row in games)

    with closing(connect()) as db:
        batch = cohorts(db, "development")[0]
        observed = build(db, batch)
        synthetic = build(db, batch, random.Random(5))
    assert synthetic.total == observed.total
    assert synthetic.allied != observed.allied
    assert sum(observed.allied.values()) == sum(synthetic.allied.values()) == 20 * len(batch.reference)
