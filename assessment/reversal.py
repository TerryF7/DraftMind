"""实验 28。交换蓝方往局消耗，检验同位置禁选反转题能否排除简单捷径。"""

import json
from collections import Counter
from contextlib import closing
from dataclasses import replace
from itertools import combinations

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .cohorts import connect
from .exchange import graphs
from .frontier import dominates, points
from .scenarios import scenarios


def winner(table, pair):
    x, y = pair
    if x in table and y in table:
        if dominates(table[x], table[y]):
            return x
        if dominates(table[y], table[x]):
            return y
    return None


def first_pair(case):
    red, blue = graphs(case)
    if not red or not blue:
        return None
    # 对第 17 手另加一次不触及双方任何补位对的模拟末禁。
    if not any(not red[h] and not blue.get(h) and len(blocked_by_pick(h)) == 1 for h in red):
        return None
    options = {h.id: h for h in case.context.legal_heroes}
    for x, y in combinations(options, 2):
        if (not red[x] or red[x] != red[y] or options[x].lanes != options[y].lanes
                or any(len(blocked_by_pick(h)) > 1 for h in (x, y))
                or (x in blue) == (y in blue)):
            continue
        fresh, spent = (x, y) if x in blue else (y, x)
        if not blue[fresh]:
            continue
        new_pool = tuple(h for h in case.opposing_pool if h.id != fresh) + (options[spent],)
        switched = graphs(replace(case, opposing_pool=new_pool))
        cases = []
        for available, (r, b) in [(fresh, (red, blue)), (spent, switched)]:
            for turn in (16, 17):
                correct = winner(points(r, b, turn), (x, y))
                cases.append((turn, available, correct))
        if all(c[2] for c in cases):
            return (x, y), cases
    return None


def shortcuts(pair, cases):
    def decide(t, available):
        other = next(h for h in pair if h != available)
        return other if t == 16 else available

    return {
        "fixed": int(all(h == pair[0] for _, _, h in cases)),
        "fresh": int(all(h == a for _, a, h in cases)),
        "turn_and_usage": int(all(h == decide(t, a) for t, a, h in cases)),
    }


def run(db):
    games = []
    for c in scenarios(db, "development", 16):
        matched = first_pair(c)
        if matched:
            games.append({"game": c.game.id, "match": c.game.match, "league": c.league,
                          **shortcuts(*matched)})
    return {"games": games, "by_season": dict(Counter(g["league"] for g in games)),
            "matches": len({r["match"] for r in games}),
            **{k: sum(r[k] for r in games) for k in ("fixed", "fresh", "turn_and_usage")}}


if __name__ == "__main__":
    with closing(connect()) as db:
        print(json.dumps(run(db), indent=2))
