"""以工作台两次相邻的单手推荐评估蓝方连续双选。"""

import asyncio
import json
from collections import Counter
from contextlib import closing
from dataclasses import replace

from bpmind.coach import Action, Context

from .cohorts import connect
from .continuations import after, pairs, preferred
from .estimates import interval, mean
from .probes import Task
from .recommend import arguments
from .responses import Reply, collect, journal_path, key
from .scenarios import scenarios


def plans(db, split):
    tasks, edges, excluded = [], {}, Counter()
    for case in scenarios(db, split, turn=18):
        options = pairs(case.context, "blue")
        if options is None:
            excluded["missing_or_conflict"] += 1
        elif not any(options.values()) or all(options.values()):
            excluded["no_contrast"] += 1
        else:
            tasks.append(Task("blue_18", case))
            edges[case.game.id] = options
    return tasks, edges, dict(excluded)


def follow_up(task, first):
    case = task.case
    ctx = case.context
    if ctx.turn != 18 or ctx.side != "blue" or ctx.kind != "pick" or first not in case.frequency:
        raise ValueError("不是可执行的蓝方双选首手")
    hero = next(h for h in ctx.legal_heroes if h.id == first)
    action = Action(side="blue", kind="pick", heroId=hero.id, hero=hero.name, roles=hero.roles, lanes=hero.lanes)
    remaining = after(case.frequency, first)
    next_context = Context.model_validate({
        **ctx.model_dump(by_alias=True), "turn": 19, "history": ctx.history + [action],
        "legalHeroes": [h for h in ctx.legal_heroes if h.id in remaining],
    })
    return Task("blue_19", replace(case, context=next_context, frequency=remaining))


def next_tasks(tasks, edges, replies):
    result = {}
    for task in tasks:
        gid = task.case.game.id
        answer = replies[key(task)]
        if answer.status == "ok" and edges[gid][answer.ids[0]]:
            result[gid] = follow_up(task, answer.ids[0])
    return result


def comparison(case, options):
    pool = case.frequency
    top = preferred(pool)
    frequency = int(preferred(after(pool, top)) in options[top]) if options[top] else 0
    chance = mean([len(options[h]) / len(after(pool, h)) if options[h] else 0 for h in pool])
    return frequency, chance


def grade(tasks, edges, first, second):
    rows = []
    following = next_tasks(tasks, edges, first)
    for task in tasks:
        case = task.case
        gid = case.game.id
        options = edges[gid]
        frequency, chance = comparison(case, options)
        a = first[key(task)]
        b = second[key(following[gid])] if gid in following else None
        both = bool(b and b.status == "ok")
        completed = int(both and b.ids[0] in options[a.ids[0]])
        rows.append({
            "game": gid, "match": case.game.match, "group": case.game.group, "league": case.league,
            "valid_18": int(a.status == "ok"), "viable_18": int(gid in following),
            "valid_19_if_viable": int(both) if b else None,
            "completed": completed, "completed_if_both_valid": completed if both else None,
            "frequency": frequency, "uniform": chance, "gain_frequency": completed - frequency,
            "gain_uniform": completed - chance,
        })
    return rows


def summarize(rows):
    fields = ("valid_18", "viable_18", "valid_19_if_viable", "completed", "completed_if_both_valid",
              "frequency", "uniform", "gain_frequency", "gain_uniform")
    return {k: interval((r["match"], r[k]) for r in rows) for k in fields}


def _synthetic(task, compatible, want_fit):
    ranking = sorted(task.case.frequency, key=lambda h: ((h in compatible) != want_fit, int(h)))
    return Reply(status="ok", ids=ranking[:3], ms=0)


def controls(tasks, edges):
    results = {}
    for strategy in ("block_first", "miss_second", "complete"):
        first = {key(t): _synthetic(t, {h for h, others in edges[t.case.game.id].items() if others},
                                    strategy != "block_first") for t in tasks}
        following = next_tasks(tasks, edges, first)
        second = {key(t): _synthetic(t, edges[gid][t.case.context.history[-1].hero_id], strategy == "complete")
                  for gid, t in following.items()}
        rows = grade(tasks, edges, first, second)
        results[strategy] = {k: mean([r[k] for r in rows]) for k in ("viable_18", "completed")}
    return results


async def run(args, tasks, edges):
    paths = [journal_path(f"{args.run}-{turn}") for turn in (18, 19)]
    before = 0
    if args.live and args.limit and paths[0].exists():
        before = len(json.loads(paths[0].read_text(encoding="utf-8"))["responses"])
    start, first = await collect(tasks, paths[0], live=args.live, jobs=args.jobs, limit=args.limit)
    output = {"calls": {"18": start}}
    if len(tasks) != len(first):
        return output
    rest = list(next_tasks(tasks, edges, first).values())
    second = {}
    if rest:
        limit = args.limit - (len(first) - before) if args.limit else None
        if limit == 0:
            return output
        finish, second = await collect(rest, paths[1], live=args.live, jobs=args.jobs, limit=limit)
        if finish["model"] != start["model"]:
            raise ValueError("双选两手使用的模型不同")
        output["calls"]["19"] = finish
        if len(second) != len(rest):
            return output
    rows = grade(tasks, edges, first, second)
    return {
        **output, "overall": summarize(rows),
        **{f"by_{k}": {v: summarize([r for r in rows if r[k] == v])
                        for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
        "games": rows,
    }


def main():
    args = arguments(__doc__)
    with closing(connect()) as db:
        tasks, edges, excluded = plans(db, args.split)
    result = {"split": args.split, "scheduled": {"18": len(tasks)}, "excluded": excluded}
    if args.run:
        result.update(asyncio.run(run(args, tasks, edges)))
    else:
        result["controls"] = controls(tasks, edges)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
