"""实验 47。按战队而非当局阵营核对全局 BP 下可用的独立英雄资源。"""

import argparse
import json
from contextlib import closing
from dataclasses import dataclass

from . import audit
from .arena import ALL, Arena, bits
from .cohorts import cohorts, connect
from .contrasts import states
from .estimates import interval
from .records import roster_coverage


@dataclass(frozen=True)
class Reserve:
    capacity: int
    slack: int
    lanes: int


def resources(arena, available):
    """同一可选资源的不同形态按可胜任分路取并集，不能在两局各占一次。"""
    if available < 0 or available & ~arena.all:
        raise ValueError("出现窗口外的英雄")
    pool = {}
    for i in bits(available):
        family = arena.block[i]
        pool[family] = pool.get(family, 0) | arena.lanes[i]
    return pool


def reserve(arena, available, games):
    """每条分路复制 games 份。检查所有 31 个非空分路子集是否都能分到不同英雄。"""
    if not 1 <= games <= 5:
        raise ValueError("只评估 BO5 的 1 至 5 局需求")
    families = resources(arena, available)
    counts = {s: sum(bool(lanes & s) for lanes in families.values()) for s in range(1, ALL+1)}
    capacity = min(n // s.bit_count() for s, n in counts.items())
    slack, subset = min((n - games * s.bit_count(), s) for s, n in counts.items())
    return Reserve(capacity, slack, subset)


def summary(rows):
    return {"sides": len(rows), "tightest": min((r["slack"] for r in rows), default=None),
            **{k: interval((r["match"], r[k]) for r in rows)
               for k in ("available", "capacity", "slack", "enough", "seen")}}


def evaluate(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    rows = []
    for b in batches:
        arena = Arena.from_batch(db, b)
        players = iter(roster_coverage(db, b))
        for g, _, used in states(db, b):
            start = arena.start(used)
            # 决策时不知道何时分出胜负。总按打到第 5 局做静态容量检查。
            for camp, pool in enumerate(start.pools):
                needed = 6 - g.number
                r = reserve(arena, pool, needed)
                rows.append({
                    "game": g.id, "match": g.match, "group": g.group, "camp": camp, "number": g.number,
                    "window": b.key, "seen": next(players), "needed": needed, "capacity": r.capacity,
                    "available": len(resources(arena, pool)), "slack": r.slack, "lanes": r.lanes,
                    "enough": int(r.capacity >= needed),
                })
    return {"split": split, "overall": summary(rows), "sides": rows,
            **{f"by_{k}": {v: summary([r for r in rows if r[k] == v])
                           for v in sorted({r[k] for r in rows})} for k in ("group", "number", "seen")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
