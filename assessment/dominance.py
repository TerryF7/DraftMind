"""实验 25。比较具体集合，检查是否存在完全保留本方选择且阻挡更多对方组合的行动。"""

import json
from contextlib import closing

from .cohorts import connect
from .exchange import alternatives, graphs
from .scenarios import scenarios


def dominates(left, right):
    return left.keep >= right.keep and left.deny >= right.deny and left != right


def evaluate(db, turn):
    output = {}
    rows = []
    for case in scenarios(db, "development", turn):
        options = alternatives(*graphs(case), turn)
        if not options:
            continue
        beaten = {h for h, x in options.items() if any(dominates(other, x) for other in options.values())}
        positive = {h for h, x in options.items() if x.deny}
        rows.append({"game": case.game.id, "league": case.league,
                     "choices": len(options), "beaten": len(beaten), "positive": len(positive),
                     "contested": len(positive & beaten)})
    for league in ("20260001", "20260003", "all"):
        selected = [r for r in rows if league in ("all", r["league"])]
        output[league] = {"games": len(selected), "can_distinguish": sum(r["beaten"] > 0 for r in selected),
                          "nontrivial": sum(r["contested"] > 0 for r in selected),
                          **{key: sum(r[key] for r in selected)
                             for key in ("choices", "beaten", "positive", "contested")}}
    return {**output, "games": rows}


if __name__ == "__main__":
    with closing(connect()) as db:
        print(json.dumps({turn: evaluate(db, turn) for turn in (16, 17)}, indent=2))
