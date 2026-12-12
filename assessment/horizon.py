"""实验 40。目标对局固定，逐个缩短参考比赛日，分开检查覆盖与同一候选池上的偏好。"""

import argparse
import json
import math
from collections import defaultdict
from contextlib import closing
from statistics import fmean

from .cohorts import cohorts, connect
from .conditional import distributions, reference, statistics
from .estimates import interval, mean
from .masking import masks


def windows(batch):
    days = sorted({g.start[:10] for g in batch.reference})
    return {n: {g.match for g in batch.reference if g.start[:10] in days[-n:]}
            for n in range(1, len(days) + 1)}


def collect(db, batch):
    scopes = windows(batch)
    histories, samples = {}, {}
    for n, ids in scopes.items():
        histories[n] = statistics(reference(db, batch, include=ids))
        samples[n] = {(q.board.game.id, q.hidden): q for q in masks(db, batch, include=ids)}
    full = max(scopes)
    if any(t.keys() != samples[full].keys() for t in samples.values()):
        raise ValueError("窗口缩短后目标位置有变化")
    for n, current in samples.items():
        grouped = defaultdict(list)
        for key, q in current.items():
            wide = samples[full][key]
            if not set(q.board.choices) <= set(wide.board.choices):
                raise ValueError("缩短窗口不能新增可补位候选")
            item = {"inside": int(q.hidden in q.board.choices), "gain": 0.0}
            if not q.reason:
                # 两次均使用较短参考期生成的同一个候选池，只有计数的时间范围不同。
                recent = distributions(q.board, histories[n])
                longer = distributions(q.board, histories[full])
                item["gain"] = math.log(recent["allies"][q.hidden] / recent["popularity"][q.hidden])
                for k in ("popularity", "allies"):
                    item[k] = math.log(longer[k][q.hidden] / recent[k][q.hidden])
            grouped[key[0]].append(item)
        for g in batch.target:
            vals = grouped[g.id]
            if len(vals) != 10:
                raise ValueError("每局需核对十个位置")
            eligible = [v for v in vals if "allies" in v]
            yield n, {
                "game": g.id, "match": g.match, "window": batch.key, "league": batch.league,
                "inside": sum(v["inside"] for v in vals), "eligible": len(eligible),
                "gain": fmean(v["gain"] for v in vals),
                **{k: mean([v[k] for v in eligible]) for k in ("popularity", "allies")},
            }


def summarize(rows):
    stats = {k: interval((r["match"], r[k]) for r in rows)
             for k in ("gain", "full_gain_difference", "popularity", "allies")}
    return {"games": len(rows), "slots": len(rows) * 10, "inside": sum(r["inside"] for r in rows),
            "eligible": sum(r["eligible"] for r in rows), **stats}


def evaluate(db, split):
    grouped = defaultdict(list)
    for batch in cohorts(db, split):
        for n, row in collect(db, batch):
            grouped[n].append(row)
    full = max(grouped)
    result = {}
    for n, rows in grouped.items():
        for item, baseline in zip(rows, grouped[full], strict=True):
            if item["game"] != baseline["game"]:
                raise ValueError("窗口比较需要按小局配对")
            item["full_gain_difference"] = baseline["gain"] - item["gain"]
        result[n] = {"overall": summarize(rows),
                     "by_league": {k: summarize([r for r in rows if r["league"] == k])
                                   for k in sorted({r["league"] for r in rows})}, "games": rows}
    return {"split": split, "full": full, "days": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), indent=2, ensure_ascii=False))
