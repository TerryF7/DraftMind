"""实验 45。用末五手精确解区分首选排序与推荐名单的遗漏，始终离线。"""

import argparse
import json
from contextlib import closing

from . import denial, reserve
from .cohorts import connect
from .estimates import interval
from .minimax import boards
from .responses import key, recorded
from .search import sign


def compare(utility, order):
    """不为未交付或没有可补完路径的行动编造分值。热度名单从同一可补完池选取。"""
    if not utility or len(order) != len(set(order)):
        raise ValueError("需要非空行动池及无重复名单")
    chosen = [i for i in order if i in utility]
    valid = bool(order)
    viable = valid and order[0] in utility
    optimum = max(utility.values())
    result = {"valid": int(valid), "viable": int(viable), "any_viable": int(bool(chosen)),
              "top_optimal": int(viable and utility[order[0]] == optimum),
              "contains_optimum": int(any(utility[i] == optimum for i in chosen))}
    if viable:
        first = utility[order[0]]
        best = max(utility[i] for i in chosen)
        hot = sorted(utility)[:len(order)]
        hot_best = max(utility[i] for i in hot)
        result.update(first=optimum - first, list_gap=optimum - best, rank_gap=best - first,
                      hot=optimum - utility[hot[0]], hot_list=optimum - hot_best,
                      over_hot=first - utility[hot[0]], over_hot_list=best - hot_best)
    return result


def summarize(rows):
    keys = ("valid", "viable", "any_viable", "top_optimal", "contains_optimum", "first", "list_gap",
            "rank_gap", "hot", "hot_list", "over_hot", "over_hot_list")
    return {k: interval((r["match"], r.get(k)) for r in rows) for k in keys}


def evaluate(db, split, turn, run):
    if split not in ("development", "finals") or turn not in (16, 17):
        raise ValueError("需要开发或年度总决赛的末禁或第四选批次")
    tasks = (denial.experiments(db, split) if turn == 16 else reserve.plans(db, split))[0]
    cached = recorded(tasks, run)
    by_game = {t.case.game.id: cached[key(t)] for t in tasks}
    rows = []
    for case, arena, pos, values in boards(db, split, turn):
        game = case.game
        if pos is None or game.id not in by_game:
            continue
        reply = by_game[game.id]
        utility = {i: sign(pos) * val for i, val in values.items()}
        order = [arena.index[h] for h in reply.ids]
        rows.append({"game": game.id, "match": game.match, "group": game.group, **compare(utility, order)})
    return {"batch": len(tasks), "measurable": len(rows), "overall": summarize(rows), "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    parser.add_argument("--ban", required=True)
    parser.add_argument("--reserve", required=True)
    args = parser.parse_args()
    with closing(connect()) as db:
        result = {turn: evaluate(db, args.split, turn, run) for turn, run in ((16, args.ban), (17, args.reserve))}
    print(json.dumps(result, ensure_ascii=False, indent=2))
