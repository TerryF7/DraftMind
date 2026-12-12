"""比较红方首选后，在最不利蓝方双选下能够保留的末选个数。"""

from collections import Counter
from contextlib import closing

from .budget import EXTRA, configure
from .cohorts import connect
from .endgame import boards
from .estimates import interval, mean
from .probes import Task
from .recommend import arguments, execute
from .responses import key


def plans(db, split):
    tasks, options, excluded = [], {}, {}
    for case, data, reason in boards(db, split):
        if not data:
            excluded[case.game.id] = reason
        elif len({v.worst for v in data.values()}) == 1:
            excluded[case.game.id] = "tied"
        else:
            tasks.append(Task("red_17", case))
            options[case.game.id] = data
    return tasks, options, excluded


def comparison(case, data):
    def priority(h):
        return -case.frequency[h], int(h)

    popular = min(data, key=priority)
    largest = min(data, key=lambda h: (-data[h].before, priority(h)))
    values = [v.worst for v in data.values()]
    maximum = max(values)
    return {
        "options": len(data), "min": min(values), "best": maximum, "spread": maximum - min(values),
        "uniform": mean(values), "frequency": data[popular].worst, "immediate": data[largest].worst,
        "gain_over_immediate": maximum - data[largest].worst,
        "changed": int(data[largest].worst != maximum),
    }


def decisions(tasks, options, replies=None):
    rows = []
    for t in tasks:
        c = t.case
        data = options[c.game.id]
        row = {"game": c.game.id, "match": c.game.match, "league": c.league, "group": c.game.group,
               **comparison(c, data)}
        if replies is not None:
            reply = replies[key(t)]
            valid = reply.status == "ok"
            selected = data.get(reply.ids[0]) if valid else None
            held = selected.worst if selected else 0
            row.update({
                "valid": int(valid), "viable": int(selected is not None),
                "held": held, "held_if_valid": held if valid else None,
                "regret": row["best"] - held, "regret_if_valid": row["best"] - held if valid else None,
                "advantage": held - row["uniform"], "advantage_if_valid": held - row["uniform"] if valid else None,
                "optimum": int(held == row["best"]),
            })
        rows.append(row)
    return rows


def summarize(rows):
    fields = ("min", "best", "spread", "uniform", "frequency", "immediate", "gain_over_immediate", "changed",
              "valid", "viable", "held", "held_if_valid", "regret", "regret_if_valid",
              "advantage", "advantage_if_valid", "optimum")
    return {k: interval((r["match"], r[k]) for r in rows) for k in fields if rows and k in rows[0]}


def controls(tasks, options):
    rows = decisions(tasks, options)
    return {
        "all": summarize(rows),
        "games": dict(Counter(r["league"] for r in rows)),
        "different": dict(Counter(r["league"] for r in rows if r["changed"])),
    }


def report(tasks, options, replies):
    rows = decisions(tasks, options, replies)
    return {
        "overall": summarize(rows),
        **{f"by_{k}": {v: summarize([r for r in rows if r[k] == v])
                        for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
        "games": rows,
    }


if __name__ == "__main__":
    args = arguments(__doc__, allow_expanded=True)
    with closing(connect()) as db:
        tasks, options, excluded = plans(db, args.split)
    if args.expanded:
        tasks = [Task(EXTRA, t.case) for t in tasks]
    execute(tasks, excluded, args, lambda t: controls(t, options), lambda t, r: report(t, options, r),
            configure=configure if args.expanded else None)
