"""合成末段穷举与真实模拟前缀的交叉验证。"""

from contextlib import closing
from functools import lru_cache
from random import Random

import pytest

from assessment.arena import ALL, ORDER, Arena, Position, bits, cover
from assessment.cohorts import connect
from assessment.contrasts import LANES
from assessment.minimax import boards, comparison, exact
from assessment.search import decide, sign


def tiny():
    # 合成。两边各缺两路，留两个同属元流之子的形态及一位摇摆英雄。
    heroes = ["1", "2", "3", "4", "5", "6", "581", "582", "9"]
    ranges = [(0,), (1,), (0,), (1,), (0,), (1,), (0,), (1,), (0, 1)]
    catalog = {h: {LANES[r]: 1 for r in roles} for h, roles in zip(heroes, ranges)}
    return Arena(catalog, {h: 12 - i for i, h in enumerate(heroes)})


def test_cover_allows_flex_and_masks_entire_family_only_for_pick():
    a = tiny()
    x, y = a.index["581"], a.index["582"]
    pos = a.start()
    assert cover((ALL,), 3) == (29, 30)
    assert cover(cover((ALL,), 3), 1) == (28,)
    new = a.advance(pos, x)
    assert new.pools[0] & (1 << y) and new.pools[1] & (1 << y)
    with pytest.raises(ValueError):
        a.advance(new, x)
    fourth = Position(4, pos.pools, pos.vacant)
    new = a.advance(fourth, y)
    assert all(not p & a.block[x] for p in new.pools)
    spent = a.start(({"581", "582"}, {"2"}))
    assert x in bits(a.choices(spent)) and a.index["2"] not in bits(a.choices(spent))
    with pytest.raises(ValueError, match="消耗"):
        a.start(((), {"2"}), ("2",))
    assert a.start(prefix=("1", "2", "3", "4", "7777")) is None


def brute(arena, pos):
    @lru_cache(None)
    def value(s):
        if s.complete or not arena.choices(s):
            return arena.terminal(s)
        better = max if ORDER[s.played][0] == 0 else min
        return better(value(arena.advance(s, i)) for i in bits(arena.choices(s)))

    return {i: value(arena.advance(pos, i)) for i in bits(arena.choices(pos))}


def test_independent_pair_enumeration_matches_full_game_tree():
    a = tiny()
    rng = Random(812)
    for _ in range(12):
        available = [rng.sample(a.ids, rng.randint(4, len(a.ids))) for _ in range(2)]
        pools = tuple(a.mask(p) for p in available)

        def graph(pool):
            result = {h: set() for h in pool}
            for h in pool:
                for k in pool:
                    if k == h or {h, k} == {"581", "582"}:
                        continue
                    if a.lanes[a.index[h]] | a.lanes[a.index[k]] == 3:
                        result[h].add(k)
            return result

        for turn in (16, 17):
            pos = Position(turn - 1, pools, ((3,), (3,)))
            values = exact(a, graph(available[1]), graph(available[0]), turn)
            assert values == brute(a, pos)
            if values:
                result = comparison(a, pos, values, 9, 12, 4)
                assert result["uct"] == result["within"] + result["pruned"]
                assert all(result[k] >= 0 for k in ("within", "pruned", "hot", "uct", "rollout"))


def test_consecutive_picks_use_actual_actor_and_search_is_deterministic():
    a = tiny()
    state = Position(17, (a.all, a.all), ((3,), (1,)))
    assert sign(state) == sign(a.advance(state, 0)) == 1
    for policy in ("rollout", "uct"):
        assert decide(a, state, policy, 123) == decide(a, state, policy, 123)
    with pytest.raises(ValueError, match="预算"):
        decide(a, state, "uct", 0, budget=2)
    assert decide(a, Position(20, (0, 0), ((0,), (0,))), "uct", 1) is None
    assert a.terminal(Position(19, (0, 0), ((0,), (1,)))) == a.failure
    with pytest.raises(ValueError, match="非终局"):
        a.terminal(state)


def test_real_simulated_suffix_rejects_illegal_branches_and_preserves_actual_teams():
    with closing(connect()) as db:
        for turn in (16, 17):
            case, a, pos, values = next(row for row in boards(db, "finals", turn) if row[1] is not None)
            assert pos.played == turn - 1 and values.keys() == set(bits(a.choices(pos)))
            assert {a.ids[i] for i in bits(pos.pools[1])} == set(case.frequency)
            assert set(a.ids[i] for i in bits(pos.pools[0])) == {h.id for h in case.opposing_pool}
            for strategy in ("hot", "rollout", "uct"):
                s = pos
                while not s.complete:
                    action = decide(a, s, strategy, 3, budget=12)
                    s = a.advance(s, action)
                assert s.vacant == ((0,), (0,))
                assert abs(s.value) < a.failure
