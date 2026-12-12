"""实验 29。分别固定蓝方和红方组合数，检验对方压制和己方保护能否同时反转。"""

from collections import defaultdict
from contextlib import closing

from .ban_cases import questions
from .cohorts import connect
from .estimates import interval
from .ordering import OrderProtocol
from .recommend import arguments, execute


def summary(rows):
    fields = ("valid", "deny", "protect", "complete", "per_question")
    return {k: interval((row["match"], row[k]) for row in rows) for k in fields}


def grade(items, selected):
    groups = defaultdict(dict)
    for q in items:
        h = selected[OrderProtocol.digest(q.task)]
        groups[q.task.game.id][q.task.label] = q, h
    rows = []
    for gid, parts in groups.items():
        if parts.keys() != {"deny_0", "deny_1", "protect_0", "protect_1"}:
            raise ValueError("末禁四题组不完整")
        first = parts["deny_0"][0].task
        correct = {k: int(q.answer == h) for k, (q, h) in parts.items()}
        rows.append({
            "game": gid, "match": first.game.match, "league": first.league, "group": first.game.group,
            "valid": int(all(h is not None for q, h in parts.values())),
            "deny": correct["deny_0"] * correct["deny_1"],
            "protect": correct["protect_0"] * correct["protect_1"],
            "complete": int(all(correct.values())), "per_question": sum(correct.values()) / 4,
        })
    return {"overall": summary(rows),
            **{f"by_{k}": {v: summary([r for r in rows if r[k] == v])
                           for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
            "games": rows}


def controls(items):
    totals = {}
    for k in ("fixed", "deny", "protect", "both"):
        choices = {}
        for q in items:
            held = q.held if k in ("protect", "both") else (0, 0)
            denied = q.denied if k in ("deny", "both") else (0, 0)
            position = max(range(2), key=lambda i: (held[i], denied[i]))
            choices[OrderProtocol.digest(q.task)] = q.task.payload["candidates"][position]["id"]
        totals[k] = grade(items, choices)["overall"]
    return totals


def run(args, items, excluded):
    def report(_, replies):
        answers = {k: v.ids[0] if v.status == "ok" else None for k, v in replies.items()}
        return grade(items, answers)

    execute([q.task for q in items], excluded, args, lambda _: controls(items), report,
            protocol=OrderProtocol)


if __name__ == "__main__":
    args = arguments(__doc__)
    with closing(connect()) as db:
        items, excluded = questions(db, args.split)
    run(args, items, excluded)
