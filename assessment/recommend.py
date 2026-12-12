"""评估红方模拟末选。默认只在本地运行合成对照，显式指定 --live 才请求模型。"""

import argparse
import asyncio
import json
from collections import Counter, defaultdict
from contextlib import closing

from .cohorts import connect
from .estimates import interval
from .objectives import finishers
from .probes import experiments
from .responses import Reply, Workbench, collect, journal_path, key


def synthetic(tasks, policy):
    """三种均满足接口约束的合成推荐器。fixed 在换位时仍沿用原题的选择。"""
    result, initial = {}, {}
    for task in tasks:
        case = task.case
        eligible = finishers(case.context)
        if policy == "fixed":
            eligible = initial.setdefault(case.game.id, eligible)
        ordered = sorted(case.frequency, key=lambda h: ((h in eligible) == (policy == "wrong"), int(h)))
        result[key(task)] = Reply(status="ok", ids=ordered[:3], ms=0)
    return result


def grade(tasks, replies):
    """对每个原局计一次，成对任务的分母只由预先确定的题目产生。"""
    groups = defaultdict(dict)
    for task in tasks:
        case = task.case
        reply = replies[key(task)]
        valid = reply.status == "ok"
        pool = case.frequency
        possible = finishers(case.context)
        popular = min(pool, key=lambda h: (-pool[h], int(h)))
        first = reply.ids[0] if valid else None
        rate = len(possible.intersection(reply.ids)) / len(reply.ids) if valid else 0
        groups[case.game.id][task.label] = {
            "match": case.game.match, "group": case.game.group, "league": case.league,
            "valid": int(valid), "choice": first, "first": int(first in possible),
            "share": rate, "all_fit": int(rate == 1), "uniform": len(possible) / len(pool),
            "frequency": int(popular in possible), "options": len(possible), "pool": len(pool),
        }

    rows = []
    for gid, variants in groups.items():
        base, reverse = variants["original"], variants["reverse"]
        switch = variants.get("switch")
        joint = base["first"] * switch["first"] if switch else None
        chance = base["uniform"] * switch["uniform"] if switch else None
        rows.append({
            "game": gid, **base,
            "first_if_valid": base["first"] if base["valid"] else None,
            "gain_uniform": base["first"] - base["uniform"],
            "gain_frequency": base["first"] - base["frequency"],
            "reverse_first": reverse["first"],
            "reverse_both": base["first"] * reverse["first"],
            "same_id_if_valid": (int(base["choice"] == reverse["choice"])
                                 if base["valid"] and reverse["valid"] else None),
            "switch_both": joint, "switch_uniform": chance,
            "switch_gain": joint - chance if switch else None,
        })
    return rows


def summarize(rows):
    keys = ("valid", "first", "first_if_valid", "share", "all_fit", "uniform", "frequency",
            "gain_uniform", "gain_frequency", "reverse_first", "reverse_both", "same_id_if_valid",
            "switch_both", "switch_uniform", "switch_gain")
    return {field: interval((r["match"], r[field]) for r in rows) for field in keys}


def report(tasks, replies):
    rows = grade(tasks, replies)
    return {
        "overall": summarize(rows),
        **{f"by_{key}": {v: summarize([r for r in rows if r[key] == v])
                          for v in sorted({r[key] for r in rows})} for key in ("league", "group")},
        "games": rows,
    }


def controls(tasks):
    output = {}
    for policy in ("wrong", "fixed", "adapt"):
        rows = grade(tasks, synthetic(tasks, policy))
        output[policy] = {k: interval((r["match"], r[k]) for r in rows)
                          for k in ("valid", "first", "reverse_both", "switch_both")}
    return output


def arguments(description, *, allow_expanded=False, allow_replication=False):
    parser = argparse.ArgumentParser(description=description)
    choices = ("development", "finals") + (("replication",) if allow_replication else ())
    parser.add_argument("--split", choices=choices, default="development")
    parser.add_argument("--run", help="本地批次名。未指定时只计算合成对照")
    parser.add_argument("--live", action="store_true", help="使用本机已保存的模型连接，可能收费")
    parser.add_argument("--limit", type=int, help="本次至多新增多少条调用。未完成全批时只报进度")
    parser.add_argument("--jobs", type=int, default=4, help="并发请求数，1–8")
    if allow_expanded:
        parser.add_argument("--expanded", action="store_true", help="只在开发集诊断 2,400 tokens 上限")
    args = parser.parse_args()
    if allow_expanded and args.expanded and (args.split != "development" or not args.run):
        parser.error("--expanded 需要指定开发集批次")
    if args.live and not args.run:
        parser.error("--live 需要 --run 指定批次名")
    if args.limit is not None and not args.live:
        parser.error("--limit 仅适用于 --live")
    return args


def execute(tasks, excluded, args, control_fn, report_fn, *, configure=None, protocol=Workbench):
    result = {
        "split": args.split, "scheduled": dict(Counter(t.label for t in tasks)),
        "excluded": dict(Counter(excluded.values())),
    }
    if not args.run:
        result["controls"] = control_fn(tasks)
    else:
        metadata, replies = asyncio.run(collect(tasks, journal_path(args.run), live=args.live,
                                                limit=args.limit, jobs=args.jobs, configure=configure,
                                                protocol=protocol))
        result["calls"] = metadata
        if len(tasks) == len(replies):
            result.update(report_fn(tasks, replies))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    args = arguments(__doc__, allow_replication=True)
    with closing(connect()) as db:
        tasks, excluded = experiments(db, args.split)
    execute(tasks, excluded, args, controls, report)
