"""实验 27。固定已交付名单，比较直接重排与对逐场证据删减稳健的重排。"""

import argparse
import asyncio
import json
from collections import Counter
from contextlib import closing
from dataclasses import replace

from . import denial, reserve
from .cohorts import cohorts, connect
from .contrasts import LANES, lane_reference
from .estimates import interval
from .exchange import graphs
from .frontier import dominates, points
from .responses import collect, journal_path, key


def reduced(case, counts):
    """原名单与模拟禁选不变。缩小证据时两边可选池只能减少。"""
    def pool(heroes):
        return [h.model_copy(update={"lanes": [lane for lane in LANES if counts[h.id][lane]]})
                for h in heroes if h.id in counts]

    visible = [a.model_copy(update={"lanes": [k for k in LANES if counts.get(a.hero_id, {}).get(k)]})
               for a in case.context.history]
    candidates = pool(case.context.legal_heroes)
    ctx = case.context.model_copy(update={"history": visible, "legal_heroes": candidates})
    return replace(case, context=ctx, opposing_pool=tuple(pool(case.opposing_pool)),
                   frequency={h.id: counts[h.id].total() for h in candidates})


def choose(order, table, checks=()):
    """只考虑能替代原首选的同名单英雄，互不支配时按原始排序。"""
    first = order[0]
    choices = [x for x in order[1:] if all(
        x in grid and first in grid and dominates(grid[x], grid[first]) for grid in (table, *checks)
    )]
    return next((x for x in choices if not any(dominates(table[y], table[x]) for y in choices)), first)


def status(first, other, checks):
    if first == other:
        return "unchanged"
    if any(first not in c or other not in c for c in checks):
        return "unverified"
    if any(c[other].held < c[first].held or c[other].denied < c[first].denied for c in checks):
        return "lost_axis"
    if any(c[other] == c[first] for c in checks):
        return "tied"
    return "stable"


def measure(order, table, checks):
    def efficient(h):
        return int(h in table and not any(dominates(p, table[h]) for p in table.values()))

    first = order[0]
    fast = choose(order, table)
    stable = choose(order, table, checks)
    return {
        "original": efficient(first), "reordered": efficient(fast), "stable": efficient(stable),
        "changed": int(first != fast), "confirmed": int(first != stable),
        "gain": efficient(fast) - efficient(first), "stable_gain": efficient(stable) - efficient(first),
        "check": status(first, fast, checks),
    }


def summary(rows):
    fields = ("original", "reordered", "stable", "changed", "confirmed", "gain", "stable_gain")
    return {"eligible": len(rows), "valid": sum(r["valid"] for r in rows),
            "checks": dict(Counter(r["check"] for r in rows)),
            "all": {k: interval((r["match"], r.get(k, 0)) for r in rows) for k in fields},
            "on_valid": {k: interval((r["match"], r.get(k)) for r in rows) for k in fields}}


def evaluate(db, split, turn, run):
    tasks = (denial.experiments(db, split) if turn == 16 else reserve.plans(db, split))[0]
    _, answers = asyncio.run(collect(tasks, journal_path(run)))
    omissions = {}
    for batch in cohorts(db, split):
        matches = {g.match for g in batch.reference}
        evidence = [lane_reference(db, batch, include=matches - {m})[0] for m in sorted(matches)]
        omissions.update({g.id: evidence for g in batch.target})

    rows = []
    for task in tasks:
        case = task.case
        table = points(*graphs(case), turn)
        if not table:
            continue
        reply = answers[key(task)]
        row = {"game": case.game.id, "match": case.game.match, "league": case.league,
               "valid": int(reply.status == "ok"), "check": "failed"}
        if reply.status == "ok":
            order = reply.ids
            checks = []
            # 没有任何更优替代项时，删减后的附加限制不可能新增候选。
            if choose(order, table) != order[0]:
                checks = [points(*graphs(reduced(case, counts)), turn) for counts in omissions[case.game.id]]
            row.update(measure(order, table, checks))
        rows.append(row)
    return {"overall": summary(rows), "by_league": {
        k: summary([r for r in rows if r["league"] == k]) for k in sorted({r["league"] for r in rows})
    }, "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ban", help="实验 11 的本机批次")
    group.add_argument("--reserve", help="实验 19 的默认上限本机批次")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split, 16 if args.ban else 17, args.ban or args.reserve),
                         ensure_ascii=False, indent=2))
