"""实验 30。给定同场、同侧、同五人的胜局总数，检验阵容偏好能否定位获胜局。"""

import json
import math
from collections import defaultdict
from contextlib import closing
from itertools import combinations
from statistics import fmean

from .cohorts import cohorts, connect
from .conditional import distributions, reference, statistics
from .estimates import interval
from .masking import masks
from .records import squads, won


def signals(db, batch):
    hits = defaultdict(list)
    counts = statistics(reference(db, batch))
    for q in masks(db, batch):
        if q.reason:
            continue
        dist = distributions(q.board, counts)
        hits[q.board.game.id, q.board.camp].append(
            math.log(dist["allies"][q.hidden] / dist["popularity"][q.hidden]))
    rows = []
    for g in batch.target:
        blue, red = hits[g.id, 0], hits[g.id, 1]
        complete = len(blue) == len(red) == 5
        difference = fmean(blue) - fmean(red) if complete else 0
        rows.append((g, squads(db, g), difference, complete, batch.league))
    return rows


def conditional(values, outcomes):
    if len(values) != len(outcomes) or set(outcomes) - {0, 1}:
        raise ValueError("胜负标签不符")
    n, k = len(values), sum(outcomes)
    if not 0 < k < n:
        return None
    # 固定胜局数 k 后，各个可能的胜局集合都含相同的 k 倍战队实力项，归一化时消去。
    totals = [sum(xs) for xs in combinations(values, k)]
    high = max(totals)
    observed = sum(x for x, y in zip(values, outcomes, strict=True) if y)
    loss = high - observed + math.log(sum(math.exp(x - high) for x in totals))
    pairs = [0.5 if x == y else float(x > y)
             for x, win in zip(values, outcomes, strict=True) if win
             for y, defeat in zip(values, outcomes, strict=True) if not defeat]
    return {"flat": math.log(len(totals)), "loss": loss, "gain": math.log(len(totals)) - loss,
            "pairs": len(pairs), "preference": fmean(pairs), "informative": int(max(values) != min(values))}


def summarize(blocks):
    series = defaultdict(list)
    for block in blocks:
        series[block["match"]].append(block)
    return {"blocks": len(blocks), "pairs": sum(b["pairs"] for b in blocks),
            "complete": sum(b["complete"] for b in blocks), "informative": sum(b["informative"] for b in blocks),
            **{key: interval((mid, fmean(b[key] for b in subset)) for mid, subset in series.items())
               for key in ("flat", "loss", "gain", "preference")}}


def evaluate(db):
    inputs = [r for b in cohorts(db, "development") for r in signals(db, b)]
    by_side = defaultdict(list)
    for g, sides, delta, complete, league in inputs:
        by_side[g.match, sides, league].append((g, delta, complete))
    results = []
    for (match, _, league), rows in by_side.items():
        stats = conditional([x[1] for x in rows], [won(db, x[0].id) for x in rows])
        if stats:
            results.append({"match": match, "group": rows[0][0].group, "season": league,
                            "complete": int(all(x[2] for x in rows)), **stats})
    return {"games": len(inputs), "both_covered": sum(r[3] for r in inputs), "overall": summarize(results),
            "fully_observed": summarize([r for r in results if r["complete"]]),
            "by_league": {k: summarize([r for r in results if r["season"] == k]) for k in sorted({r["season"] for r in results})},
            "by_group": {k: summarize([r for r in results if r["group"] == k])
                         for k in sorted({r["group"] for r in results})}, "blocks": results}


if __name__ == "__main__":
    with closing(connect()) as db:
        print(json.dumps(evaluate(db), ensure_ascii=False, indent=2))
