"""实验 43。压缩末五手为红四、蓝双选和红五，穷举每个首手的最坏回复。"""

import argparse
import json
from contextlib import closing
from functools import cache

from . import audit
from .arena import Arena, bits
from .cohorts import cohorts, connect
from .contrasts import states
from .estimates import interval
from .exchange import edges, graphs
from .scenarios import scenarios
from .search import decide, options, sign

POLICIES = ("hot", "rollout", "uct")


def exact(arena, red, blue, turn, *, peer_counts=None):
    """直接由两张搭档图求解。所有值以蓝方为正，位次越小表示参考期出场越多。"""
    if turn not in (16, 17):
        raise ValueError("精确求解只接受第 16、17 手")
    idx = arena.index
    power = arena.weights if peer_counts is None else tuple(peer_counts[h] for h in arena.ids)
    failure = 5 * max(power) + 1
    partners = {idx[h]: arena.mask(others) for h, others in red.items()}
    blue_pairs = []
    for a, b in sorted(edges(blue)):
        i, j = idx[a], idx[b]
        blue_pairs.append(((1 << i) | (1 << j), arena.block[i] | arena.block[j],
                           power[i] + power[j]))

    @cache
    def strongest(mask):
        if peer_counts is None:
            return power[(mask & -mask).bit_length() - 1]
        return max(power[h] for h in bits(mask))

    def best_blue(first, last, banned):
        best = -failure
        for pair, removed, strength in blue_pairs:
            if pair & (arena.block[first] | banned):
                continue
            replies = last & ~removed
            if not replies:
                return failure
            best = max(best, strength - power[first] - strongest(replies))
        return best

    def replies(banned):
        return {h: best_blue(h, last & ~banned, banned) for h, last in partners.items()
                if not (1 << h) & banned and last & ~banned}

    if turn == 17:
        return replies(0)
    return {ban: min(replies(1 << ban).values(), default=failure) for ban in partners}


def comparison(arena, pos, values, seed, budget, width):
    if not values or set(values) != set(bits(arena.choices(pos))):
        raise ValueError("搜索与独立枚举的可行动作不一致")
    utility = {i: sign(pos) * value for i, value in values.items()}
    optimum = max(utility.values())
    restricted = max(utility[i] for i in options(arena, pos, width))
    result = {
        "choices": len(values), "distinct": int(min(utility.values()) < optimum),
        "pruned": optimum - restricted, "forced": int(any(abs(x) == arena.failure for x in utility.values())),
    }
    for policy in POLICIES:
        move = decide(arena, pos, policy, seed, budget=budget, width=width)
        result[policy] = optimum - utility[move]
        result[policy + "_optimal"] = int(utility[move] == optimum)
    result["uct_gain"] = result["hot"] - result["uct"]
    result["rollout_gain"] = result["hot"] - result["rollout"]
    result["over_rollout"] = result["rollout"] - result["uct"]
    result["within"] = result["uct"] - result["pruned"]
    return result


def summarize(rows):
    fields = ("hot", "rollout", "uct", "pruned", "within", "uct_gain", "rollout_gain", "over_rollout",
              "hot_optimal", "rollout_optimal", "uct_optimal")
    return {"games": len(rows), "distinct": sum(r["distinct"] for r in rows),
            "forced": sum(r["forced"] for r in rows),
            **{k: interval((r["match"], r[k]) for r in rows) for k in fields}}


def boards(db, split, turn):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    starts = {}
    for b in batches:
        arena = Arena.from_batch(db, b)
        for g, _, used in states(db, b):
            starts[g.id] = arena, used
    for case in scenarios(db, split, turn):
        arena, used = starts[case.game.id]
        pos = arena.start(used, tuple(a.hero_id for a in case.context.history))
        red, blue = graphs(case)
        if not pos or not red or not blue or not any(red.values()) or not any(blue.values()):
            yield case, None, None, None
            continue
        if (set(red) != {arena.ids[i] for i in bits(pos.pools[1])}
                or set(blue) != {arena.ids[i] for i in bits(pos.pools[0])}):
            raise ValueError("独立复算的跨局候选池不符")
        yield case, arena, pos, exact(arena, red, blue, turn)


def evaluate(db, split, turn, budget=96, width=6, seed=0):
    rows, excluded = [], 0
    for c, arena, pos, values in boards(db, split, turn):
        if pos is None:
            excluded += 1
            continue
        game = c.game
        measures = comparison(arena, pos, values, f"end/{seed}/{game.id}/{turn}", budget, width)
        rows.append({"game": game.id, "match": game.match, "group": game.group, **measures})
    return {"overall": summarize(rows), "excluded": excluded, "games": rows,
            "by_group": {k: summarize([r for r in rows if r["group"] == k])
                         for k in sorted({r["group"] for r in rows})}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    parser.add_argument("--budget", type=int, default=96)
    parser.add_argument("--width", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps({"split": args.split, "budget": args.budget, "width": args.width, "seed": args.seed,
                          **{t: evaluate(db, args.split, t, args.budget, args.width, args.seed) for t in (16, 17)}},
                         ensure_ascii=False, indent=2))
