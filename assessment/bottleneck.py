"""实验 48。改变当前一名英雄后，后续各局最少获支持的位置还能保留多少参考出场数。"""

import argparse
import json
from collections import Counter, defaultdict
from contextlib import closing
from statistics import fmean

from data.kpl_dataset.release.bp_history import blocked_by_pick

from . import audit
from .arena import ALL, Arena, bits
from .cohorts import cohorts, connect
from .conditional import reference, statistics
from .contrasts import lane_reference, states
from .estimates import interval
from .masking import positions

STRESS = (0, 2, 5)


def floors(a, stock, games, choices, *, pressure=0):
    """按分路子集求第 k 名可用资源。移除前 k 中一人时，只需改查第 k+1 名。

    极小值即最弱位置可达的出场数上界。pressure 额外移除任意若干组资源，
    相当于所有非空分路子集都要多保留同样的份数。0 表示在此压力下无法保证补全。
    """
    if not 1 <= games < 5 or pressure < 0 or not choices or choices & ~stock or stock & ~a.all:
        raise ValueError("局数、压力或可用池不符")
    groups = {a.block[i] for i in bits(choices)}
    floor, affected = a.weights[0], {}
    for subset in range(1, ALL + 1):
        k = subset.bit_count() * games + pressure
        ranked = {}
        for i in bits(stock & a.fitting[subset]):
            # 同一英雄可选形态只取满足该子集的最高出场数，不能填两个位置。
            ranked.setdefault(a.block[i], a.weights[i])
            if len(ranked) > k:
                break
        if len(ranked) < k:
            floor = 0
            break
        levels = tuple(ranked.values())
        floor = min(floor, levels[k-1])
        spare = levels[k] if len(ranked) > k else 0
        if spare < levels[k-1]:
            for group in groups.intersection(ranked):
                # 第 k+1 名本身的移除不影响第 k 名。
                if ranked[group] > spare:
                    affected[group] = min(spare, affected.get(group, spare))
    return {i: min(floor, affected.get(a.block[i], floor)) for i in bits(choices)}


def after_own_picks(arena, pool, picks):
    for h in picks:
        pool &= ~arena.mask(blocked_by_pick(h))
    return pool


def options(arena, scores):
    """最常用、当前同热度下保留最多、优先保留最多再看当前热度。"""
    hot = min(scores)
    tied = min((i for i in scores if arena.weights[i] == arena.weights[hot]), key=lambda i: (-scores[i], i))
    save = min(scores, key=lambda i: (-scores[i], i))
    return hot, tied, save


def measure(arena, scores):
    hot, tied, save = options(arena, scores)
    return {"different": int(max(scores.values()) != min(scores.values())),
            "hot": scores[hot], "protected": scores[save], "gain": scores[save] - scores[hot],
            "tie_gain": scores[tied] - scores[hot], "improvable": int(scores[save] > scores[hot]),
            "free": int(scores[tied] > scores[hot]), "cost": arena.weights[hot] - arena.weights[save]}


def summary(rows):
    by_game = defaultdict(list)
    for r in rows:
        by_game[r["match"], r["game"]].append(r)
    metrics = ("hot", "protected", "gain", "tie_gain", "cost")
    return {
        "games": len(by_game), "slots": len(rows),
        **{k: sum(r[k] for r in rows) for k in ("different", "improvable", "free")},
        **{k: interval((mid, fmean(x[k] for x in cases)) for (mid, _), cases in by_game.items()) for k in metrics},
        "cost_if_changed": interval((r["match"], r["cost"]) for r in rows if r["improvable"]),
    }


def evaluate(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    rows, excluded = [], Counter()
    for b in batches:
        roles = lane_reference(db, b)[0]
        a = Arena(roles, statistics(reference(db, b)).seen)
        for g, played, used in states(db, b):
            if g.number == 5:
                excluded["no_later_game"] += 10
                continue
            start = a.start(used)
            for board, _, _, missing in positions([(g, played, used)], roles):
                if len(board.choices) < 2:
                    excluded["no_lanes" if missing else "no_contrast"] += 1
                    continue
                # 当局对方占用及双方禁用只限制当前选择，下局恢复。
                stock = after_own_picks(a, start.pools[board.camp], board.allies)
                for pressure in STRESS:
                    scores = floors(a, stock, 5 - g.number, a.mask(board.choices), pressure=pressure)
                    rows.append({"game": g.id, "match": g.match, "group": g.group, "number": g.number,
                                 "camp": board.camp, "pressure": pressure, **measure(a, scores)})
    return {"split": split, "excluded_slots": dict(excluded),
            "overall": {p: summary([r for r in rows if r["pressure"] == p]) for p in STRESS}, "slots": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
