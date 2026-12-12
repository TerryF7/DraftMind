"""模拟蓝方末禁能直接移除对方多少个分路可行组合。"""

from contextlib import closing

from .cohorts import connect
from .continuations import pairs, preferred
from .estimates import interval, mean
from .probes import Task
from .recommend import arguments, execute
from .responses import key
from .scenarios import scenarios


def choices(context):
    if context.turn != 16 or context.kind != "ban" or context.side != "blue":
        raise ValueError("要求蓝方第二轮末禁")
    options = pairs(context, "red")
    if options is None:
        return None
    return {h: len(others) for h, others in options.items()}


def experiments(db, split):
    tasks, excluded = [], {}
    for case in scenarios(db, split, turn=16):
        degrees = choices(case.context)
        if degrees is None:
            excluded[case.game.id] = "missing_or_conflict"
        elif not any(degrees.values()) or all(degrees.values()):
            excluded[case.game.id] = "no_contrast"
        else:
            tasks.append(Task("blue_ban", case))
    return tasks, excluded


def pressure(degrees, hero):
    """禁用一种形态只删掉这一种。组合无序，每对在度数和里出现两次。"""
    if hero is not None and hero not in degrees:
        raise ValueError("禁用对象不在候选范围")
    total = sum(degrees.values()) // 2
    best = max(degrees.values())
    hit = degrees.get(hero, 0)
    return hit / total, hit / best


def controls(tasks):
    output = {}
    for policy, select in (("none", min), ("maximum", max)):
        scores = []
        for task in tasks:
            degrees = choices(task.case.context)
            hero = select(degrees, key=degrees.get)
            scores.append(pressure(degrees, hero))
        output[policy] = {"pressure": mean([s[0] for s in scores]), "relative": mean([s[1] for s in scores])}
    return output


def grade(task, reply):
    case = task.case
    degrees = choices(case.context)
    valid = reply.status == "ok"
    hero = reply.ids[0] if valid else None
    fraction, relative = pressure(degrees, hero)
    uniform = 2 / len(degrees)
    gap_only = 2 / sum(d > 0 for d in degrees.values())
    frequency = pressure(degrees, preferred(case.frequency))[0]
    return {
        "game": case.game.id, "match": case.game.match, "group": case.game.group, "league": case.league,
        "valid": int(valid), "ban_relevant": int(fraction > 0), "pressure": fraction, "relative": relative,
        "pressure_if_valid": fraction if valid else None, "uniform": uniform,
        "gap_only": gap_only, "frequency": frequency, "gain_uniform": fraction - uniform,
        "gain_frequency": fraction - frequency, "gain_gap_only": fraction - gap_only,
        "gain_gap_only_if_valid": fraction - gap_only if valid else None,
        "pairs": sum(degrees.values()) // 2, "removed": degrees.get(hero, 0),
    }


def summarize(rows):
    fields = ("valid", "ban_relevant", "pressure", "relative", "pressure_if_valid", "uniform", "gap_only",
              "frequency", "gain_uniform", "gain_frequency", "gain_gap_only", "gain_gap_only_if_valid")
    return {field: interval((r["match"], r[field]) for r in rows) for field in fields}


def report(tasks, replies):
    rows = [grade(t, replies[key(t)]) for t in tasks]
    return {
        "overall": summarize(rows),
        **{f"by_{k}": {v: summarize([r for r in rows if r[k] == v])
                        for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
        "games": rows,
    }


if __name__ == "__main__":
    args = arguments(__doc__)
    with closing(connect()) as db:
        tasks, excluded = experiments(db, args.split)
    execute(tasks, excluded, args, controls, report)
