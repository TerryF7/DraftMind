"""实验 36。计入每一个阵容位置，参考期未见的选择合并为独立类别。"""

import argparse
import json
import math
from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from statistics import fmean

from .cohorts import cohorts, connect
from .conditional import distributions, reference, statistics
from .contrasts import lane_reference, reviewed, states
from .estimates import interval
from .masking import positions

OTHER = "__unseen__"
METHODS = ("popularity", "raw_allies", "lanes", "partners")


def fit_mass(db, batch):
    """只在参考期内逐场留出，用其余系列赛估计有可行池时的入池概率。"""
    matches = {g.match for g in batch.reference}
    if len(matches) < 2:
        raise ValueError("估计入池概率至少需要两场参考系列赛")
    inside = total = 0
    excluded = {}
    for mid in sorted(matches):
        lanes, _ = lane_reference(db, batch, include=matches - {mid})
        held = tuple(g for g in batch.reference if g.match == mid)
        usable = []
        for game, draft, used, issue in reviewed(db, held):
            if issue:
                excluded[game.id] = issue
            else:
                usable.append((game, draft, used))
        for board, hidden, *_ in positions(usable, lanes):
            if board.choices:
                inside += int(hidden in board.choices)
                total += 1
    return {"inside": inside, "total": total, "excluded": excluded, "mass": (inside + 0.5) / (total + 1)}


def predict(board, blocked, counts, mass):
    """无目标英雄参数。缺分路时退回广池热度，有分路时给池外选项保留概率。"""
    if not 0 < mass < 1 or OTHER in counts.seen:
        raise ValueError("无效的入池概率或未见类别")
    ids = tuple(sorted(set(counts.seen) - set(blocked), key=int)) + (OTHER,)
    broad = distributions(replace(board, choices=ids), counts)
    base = broad["popularity"]
    result = {"popularity": base, "raw_allies": broad["allies"]}
    if not board.choices:
        return {**result, "lanes": base, "partners": base}
    if not set(board.choices) <= set(ids) - {OTHER}:
        raise ValueError("分路池包含不可用或未出现的英雄")
    restricted = distributions(board, counts)
    outside = set(ids) - set(board.choices)
    remainder = math.fsum(base[h] for h in outside)
    tail = {h: base[h] * (1 - mass) / remainder for h in ids if h in outside}
    for label, key in (("lanes", "popularity"), ("partners", "allies")):
        result[label] = {**tail, **{h: value * mass for h, value in restricted[key].items()}}
    return result


def score(predictions, hidden, known):
    label = hidden if hidden in known else OTHER
    row = {"other": int(label == OTHER)}
    for name in METHODS:
        p = predictions[name]
        if label not in p or not math.isclose(math.fsum(p.values()), 1.0) or min(p.values()) <= 0:
            raise ValueError("目标或概率分布异常，禁止静默丢题")
        row[name + "_other"] = p[OTHER]
        row[name] = -math.log(p[label])
        row[name + "_brier"] = 1 - 2 * p[label] + math.fsum(v * v for v in p.values())
    for suffix in ("", "_brier"):
        for label, before, after in (("lane_gain", "popularity", "lanes"), ("pair_gain", "lanes", "partners"),
                                     ("vs_raw", "raw_allies", "partners")):
            row[label + suffix] = row[before + suffix] - row[after + suffix]
    return row


def summary(rows):
    keys = (*METHODS, "lane_gain", "pair_gain", "vs_raw")
    return {"games": len(rows), **{k: sum(r[k] for r in rows) for k in ("slots", "other", "pool", "inside")},
            **{k + "_other": interval((r["match"], r[k + "_other"]) for r in rows) for k in METHODS},
            **{k + end: interval((r["match"], r[k + end]) for r in rows)
               for k in keys for end in ("", "_brier")}}


def evaluate(db, split):
    rows, calibration = [], {}
    for b in cohorts(db, split):
        fit = fit_mass(db, b)
        calibration[b.key] = fit
        lanes, _ = lane_reference(db, b)
        counts = statistics(reference(db, b))
        per_game = defaultdict(list)
        for board, hidden, blocked, _ in positions(states(db, b), lanes):
            forecasts = predict(board, blocked, counts, fit["mass"])
            item = score(forecasts, hidden, counts.seen)
            item.update(pool=int(bool(board.choices)), inside=int(hidden in board.choices))
            per_game[board.game.id].append(item)
        for g in b.target:
            values = per_game[g.id]
            if len(values) != 10:
                raise ValueError("每局需完整核算双方十个位置")
            row = {"window": b.key, "game": g.id, "match": g.match, "league": b.league, "group": g.group,
                   "number": g.number, "slots": 10}
            for key in values[0]:
                aggregate = sum if key in ("pool", "inside", "other") else fmean
                row[key] = aggregate(v[key] for v in values)
            rows.append(row)
    return {"split": split, "calibration": calibration, "overall": summary(rows),
            **{"by_" + key: {k: summary([r for r in rows if r[key] == k]) for k in sorted({r[key] for r in rows})}
               for key in ("league", "group")}, "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), indent=2, ensure_ascii=False))
