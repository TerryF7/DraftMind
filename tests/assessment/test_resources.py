"""全局 BP 的多形态归并、摇摆位和开局记账。合成池用独立匹配复核。"""

from contextlib import closing
from random import Random

import pytest

from assessment.arena import Arena
from assessment.cohorts import cohorts, connect
from assessment.contrasts import LANES
from assessment.records import draft
from assessment.resources import evaluate, reserve, resources
from data.kpl_dataset.release.bp_history import blocked_by_pick


def feasible(data, copies):
    """每个分路槽找一条增广路径，独立于分路子集枚举。"""
    assigned = {}

    def augment(slot, visited):
        role = 1 << (slot % 5)
        for family, lanes in data.items():
            if not lanes & role or family in visited:
                continue
            visited.add(family)
            if family not in assigned or augment(assigned[family], visited):
                assigned[family] = slot
                return True
        return False

    return all(augment(slot, set()) for slot in range(copies * 5))


def test_joint_shortage_even_when_individual_roles_look_covered():
    roles = {"581": {LANES[0]: 1}, "582": {LANES[1]: 1},
             **{str(i): {LANES[i]: 1} for i in (2, 3, 4)}}
    a = Arena(roles, dict.fromkeys(roles, 1))
    r = reserve(a, a.all, 1)
    assert r.capacity == 0 and r.slack == -1 and r.lanes == 3
    assert len(resources(a, a.all)) == 4
    with pytest.raises(ValueError):
        reserve(a, a.all, 0)
    with pytest.raises(ValueError):
        reserve(a, 1 << 10, 3)


def test_reserve_matches_augmenting_paths_for_ragged_synthetic_pools():
    rng = Random(765)
    for _ in range(30):
        roles = {str(i): dict.fromkeys(rng.sample(LANES, rng.randint(1, 3)), 1) for i in range(1, 21)}
        a = Arena(roles, dict.fromkeys(roles, 1))
        available = a.mask(rng.sample(a.ids, rng.randint(3, 20)))
        pool = resources(a, available)
        for depth in (1, 2, 3, 4, 5):
            res = reserve(a, available, depth)
            assert (res.slack >= 0) == (res.capacity >= depth) == feasible(pool, depth)


def test_reserves_follow_the_actual_team_after_side_swaps():
    with closing(connect()) as db:
        report = evaluate(db, "finals")
        batch = cohorts(db, "finals")[0]
        arena = Arena.from_batch(db, batch)
        initial = {blocked_by_pick(h) for h in arena.ids}
        rows = iter(report["sides"])
        previous, blue = {}, {}
        switched = 0
        for g in batch.target:
            switched += blue.setdefault(g.match, g.blue) != g.blue
            for team, ids in zip((g.blue, g.red), draft(db, g.id).picks, strict=True):
                row = next(rows)
                used = previous.setdefault((g.match, team), set())
                assert row["available"] == len(initial - used)
                assert row["needed"] == 6 - g.number
                used.update(blocked_by_pick(h) for h in ids)
        assert switched and report["overall"]["sides"] == 70
        assert report["overall"]["enough"]["mean"] == 1

def test_weighted_capacity_matches_explicit_resource_deletion_and_matching():
    from itertools import combinations

    from assessment.arena import bits
    from assessment.bottleneck import after_own_picks, floors

    rng = Random(8712)
    for n, games in ((9, 1), (14, 2)):
        for _ in range(4):
            ids = ["581", "582", *(str(i) for i in range(1, n-1))]
            roles = {h: dict.fromkeys(rng.sample(LANES, rng.randint(1, 3)), 1) for h in ids}
            a = Arena(roles, {h: rng.randint(1, 5) for h in ids})
            assert not after_own_picks(a, a.all, ("581",)) & (1 << a.index["582"])
            for pressure in (0, 1, 2):
                expected = {}
                for i in bits(a.all):
                    left = a.all & ~a.block[i]
                    losses = list(combinations(resources(a, left), pressure))
                    for threshold in range(5, 0, -1):
                        eligible = sum(1 << j for j in bits(left) if a.weights[j] >= threshold)
                        if all(feasible(resources(a, eligible & ~sum(drop)), games) for drop in losses):
                            break
                    else:
                        threshold = 0
                    expected[i] = threshold
                assert floors(a, a.all, games, a.all, pressure=pressure) == expected


def test_all_position_counts_and_tradeoffs_are_coherent():
    from assessment.bottleneck import STRESS, evaluate as sensitivity, floors

    with closing(connect()) as db:
        study = sensitivity(db, "finals")
        a = Arena.from_batch(db, cohorts(db, "finals")[0])
    assert study["overall"][0]["slots"] + sum(study["excluded_slots"].values()) == 350
    for p in STRESS:
        r = study["overall"][p]
        assert 0 <= r["free"] <= r["improvable"] <= r["different"] <= r["slots"]
    for rows in zip(*(iter(study["slots"]),) * 3, strict=True):
        assert tuple(r["pressure"] for r in rows) == STRESS
        assert rows[0]["protected"] >= rows[1]["protected"] >= rows[2]["protected"]
        assert all(r["gain"] >= r["tie_gain"] >= 0 and r["cost"] >= 0 for r in rows)
    with pytest.raises(ValueError):
        floors(a, 1, 0, 3)
