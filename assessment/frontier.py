"""实验 26。在不压缩另一目标的条件下，检查有无数量上更好的替代。"""

import argparse
import asyncio
import json
from contextlib import closing
from dataclasses import dataclass

from . import denial, reserve
from .cohorts import connect
from .continuations import preferred
from .endgame import responses
from .estimates import interval
from .exchange import alternatives, edges, graphs
from .responses import collect, journal_path, key
from .scenarios import scenarios


@dataclass(frozen=True)
class Point:
    held: int
    denied: int


def points(red, blue, turn):
    options = alternatives(red, blue, turn)
    if not options:
        return {}
    if turn == 16:
        return {h: Point(len(item.keep), len(item.deny)) for h, item in options.items()}
    replies = responses(red, blue)
    return {h: Point(item.worst, len(options[h].deny)) for h, item in replies.items()}


def gaps(values, current):
    """两个缺口分别允许采用不同替代项，不相加，也不声称有一个候选能同时补齐两个缺口。"""
    own = max(v.held for v in values if v.denied >= current.denied) - current.held
    pressure = max(v.denied for v in values if v.held >= current.held) - current.denied
    return own, pressure


def dominates(a, b):
    return a.held >= b.held and a.denied >= b.denied and a != b


def profile(case, turn):
    red, blue = graphs(case)
    grid = points(red, blue, turn)
    if not grid:
        return None
    front = {h for h, point in grid.items() if gaps(grid.values(), point) == (0, 0)}
    contested = {h for h, point in grid.items() if point.denied}
    prior = {h: case.frequency[h] for h in grid}
    most = preferred(prior)
    if turn == 16:
        primary = {h: p.denied for h, p in grid.items()}
    else:
        primary = {h: len(red[h]) for h in grid}
    greedy = min(grid, key=lambda h: (-primary[h], -prior[h], int(h)))
    return grid, {
        "game": case.game.id, "match": case.game.match, "league": case.league, "group": case.game.group,
        "choices": len(grid), "on_front": len(front), "positive": len(contested),
        "different": int(len(front) < len(grid)), "nontrivial": int(bool(contested - front)),
        "uniform": len(front) / len(grid), "frequency": int(most in front), "greedy": int(greedy in front),
        "enemy_pairs": len(edges(red if turn == 16 else blue)),
    }


def score(grid, answer):
    row = {"valid": int(answer.status == "ok"), "delivered": 0}
    if answer.status != "ok":
        return row
    first = grid.get(answer.ids[0])
    row["viable"] = int(first is not None)
    if first is None:
        row["front"] = 0
        return row
    own, pressure = gaps(grid.values(), first)
    beaten = any(dominates(grid[h], first) for h in answer.ids[1:] if h in grid)
    ok = int(not own and not pressure)
    return {**row, "delivered": ok, "front": ok, "lost_own": own,
            "lost_pressure": pressure, "better_listed": int(beaten)}


def summaries(rows):
    measured = [r for r in rows if "valid" in r]
    delivered = [r for r in measured if r["valid"]]

    def estimate(rs, field):
        return interval((r["match"], r.get(field)) for r in rs)

    return {
        "games": len(rows), "different": sum(r["different"] for r in rows),
        "nontrivial": sum(r["nontrivial"] for r in rows),
        "choices": sum(r["choices"] for r in rows), "positive": sum(r["positive"] for r in rows),
        **{k: estimate(rows, k) for k in ("uniform", "frequency", "greedy")},
        "measured": len(measured), "valid": len(delivered), "delivered": estimate(measured, "delivered"),
        "on_valid": {k: estimate(delivered, k) for k in (
            "front", "greedy", "frequency", "uniform", "better_listed", "lost_own", "lost_pressure", "viable")},
        "gain_on_valid": interval((r["match"], r["front"] - r["greedy"]) for r in delivered),
    }


def evaluate(db, split, turn, run=None):
    answers = {}
    if run:
        tasks = (denial.experiments(db, split) if turn == 16 else reserve.plans(db, split))[0]
        _, replies = asyncio.run(collect(tasks, journal_path(run)))
        answers = {t.case.game.id: replies[key(t)] for t in tasks}
    rows = []
    for case in scenarios(db, split, turn):
        result = profile(case, turn)
        if result is None:
            continue
        grid, row = result
        if case.game.id in answers:
            row.update(score(grid, answers[case.game.id]))
        rows.append(row)
    return {"overall": summaries(rows),
            "by_league": {k: summaries([r for r in rows if r["league"] == k])
                          for k in sorted({r["league"] for r in rows})},
            "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    parser.add_argument("--ban", help="实验 11 的本机批次")
    parser.add_argument("--reserve", help="实验 19 默认输出上限的本机批次")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps({turn: evaluate(db, args.split, turn, run)
                          for turn, run in ((16, args.ban), (17, args.reserve))}, ensure_ascii=False, indent=2))
