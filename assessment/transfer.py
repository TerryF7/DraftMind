"""在开发集按系列赛等权，检查输出上限对末禁和完整双选的影响。"""

import asyncio
import hashlib
import json
from collections import Counter, defaultdict
from contextlib import closing

from . import denial, double
from .budget import BASE, EXTRA, OutputLimit
from .cohorts import connect
from .estimates import interval
from .probes import Task
from .recommend import arguments
from .responses import Reply, collect_chain, key


def _rank(name):
    return hashlib.sha256(("delivery-1/" + name).encode()).digest()


def one_per_series(tasks):
    groups = defaultdict(list)
    for t in tasks:
        groups[t.case.game.match].append(t)
    return [min(items, key=lambda t: _rank(t.case.game.id)) for items in groups.values()]


def plans(db):
    bans, _ = denial.experiments(db, "development")
    picks, edges, _ = double.plans(db, "development")
    tasks = []
    for item in sorted(one_per_series(bans) + one_per_series(picks),
                       key=lambda t: _rank(t.case.game.id + t.label)):
        labels = [BASE, EXTRA]
        if _rank(item.case.game.id)[-1] & 1:
            labels.reverse()
        tasks.extend(Task(label, item.case) for label in labels)
    return tasks, edges


def continuing(tasks, edges, first):
    result = {}
    for t in tasks:
        if t.case.context.turn != 18:
            continue
        r = first[key(t)]
        if r.status == "ok" and edges[t.case.game.id][r.ids[0]]:
            result[key(t)] = Task(t.label, double.follow_up(t, r.ids[0]).case)
    return result


def row(t, first, next_reply, edges):
    valid = first.status == "ok"
    elapsed = first.ms
    if t.case.context.turn == 16:
        score = denial.grade(t, first)["pressure"]
        delivered = valid
    else:
        delivered = bool(next_reply and next_reply.status == "ok")
        score = int(delivered and next_reply.ids[0] in edges[t.case.game.id][first.ids[0]])
        if next_reply:
            elapsed = elapsed + next_reply.ms if None not in (elapsed, next_reply.ms) else None
    return {"first_valid": int(valid), "delivered": int(delivered), "score": score,
            "score_if_delivered": score if delivered else None, "ms": elapsed}


def summarize(pairs):
    results = {}
    for cap in (BASE, EXTRA):
        results[cap] = {
            field: interval((mid, p[cap][field]) for mid, p in pairs.items())
            for field in ("first_valid", "delivered", "score", "score_if_delivered", "ms")
        }
    results["delta"] = {
        field: interval((mid, p[EXTRA][field] - p[BASE][field]) for mid, p in pairs.items()
                        if None not in (p[EXTRA][field], p[BASE][field]))
        for field in ("first_valid", "delivered", "score", "ms")
    }
    return results


def report(tasks, edges, first, second):
    paired = {"ban": defaultdict(dict), "double": defaultdict(dict)}
    following = continuing(tasks, edges, first)
    for t in tasks:
        task_key = key(t)
        q = following.get(task_key)
        mode = "ban" if t.case.context.turn == 16 else "double"
        paired[mode][t.case.game.match][t.label] = row(t, first[task_key], second[key(q)] if q else None, edges)
    return {k: summarize(data) for k, data in paired.items()}


def configure(task, connection):
    return OutputLimit(connection, {BASE: 1200, EXTRA: 2400}[task.label])


async def evaluate(args, tasks, edges):
    calls, answers = await collect_chain(
        args, tasks, lambda first: continuing(tasks, edges, first).values(), ("first", "follow"),
        configure=configure)
    result = {"calls": calls}
    if answers is not None:
        result.update(report(tasks, edges, *answers))
    return result


def controls(tasks, edges):
    """合成失败与可行选择。用于检查多步交付分母。"""
    first = {}
    for t in tasks:
        if t.label == BASE:
            result = Reply(status="timeout", ids=[], ms=25000)
        elif t.case.context.turn == 18:
            options = edges[t.case.game.id]
            result = double.synthetic_choice(t, {h for h, others in options.items() if others}, True)
        else:
            degree = denial.choices(t.case.context)
            result = double.synthetic_choice(t, {max(degree, key=degree.get)}, True)
        first[key(t)] = result
    remaining = continuing(tasks, edges, first)
    second = {key(t): double.synthetic_choice(t, edges[t.case.game.id][t.case.context.history[-1].hero_id], True)
              for t in remaining.values()}
    return report(tasks, edges, first, second)


if __name__ == "__main__":
    args = arguments(__doc__)
    if args.split != "development":
        raise SystemExit("只使用开发窗口")
    with closing(connect()) as db:
        tasks, edges = plans(db)
    output = {"scheduled": dict(Counter(t.case.context.turn for t in tasks))}
    if args.run:
        output.update(asyncio.run(evaluate(args, tasks, edges)))
    else:
        output["controls"] = controls(tasks, edges)
    print(json.dumps(output, ensure_ascii=False, indent=2))
