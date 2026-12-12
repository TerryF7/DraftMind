"""实验 50。当前热度相同才比较下一局两种开局，换对手验证并检查打满系列赛的影响。"""

import argparse
import json
from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from statistics import fmean

from . import audit
from .cohorts import cohorts, connect
from .contrasts import states
from .estimates import interval
from .full_draft import Simulation
from .masking import positions
from .peer_search import labels
from .series import Intervention, continuation, contrast, outcome, spend


def preview(sim, case):
    """同时检查两种换边结果，只推下一局。此时不提供真实后续赛程或跨场评分数据。"""
    weights = dict(zip(sim.arena.ids, sim.arena.weights, strict=True))
    scores = []
    for opening in (0, 1):
        lineups = continuation(sim, case, case.saved, opening, "hot", one_game=True)
        if lineups is None:
            return None
        scores.append(outcome(lineups, case.saved, weights)["difference"])
    return tuple(scores)


def choose(sim, base, alternatives):
    """要求蓝红两种开局的热度差都不降低，优先提高较差情形，再比较平均增量。"""
    if len(alternatives) == 1:
        return base, (0, 0)
    original = preview(sim, base)
    if original is None:
        return base, None
    chosen, best = base, (0, 0)
    for h in alternatives:
        if h == base.hot:
            continue
        trial = replace(base, saved=h)
        visible = preview(sim, trial)
        if visible is None:
            continue
        delta = tuple(a-b for a, b in zip(visible, original, strict=True))
        if (min(delta), sum(delta)) > (min(best), sum(best)):
            chosen, best = trial, delta
    return chosen, best


def decisions(db, batch, sim):
    a = sim.arena
    for g, played, used in states(db, batch):
        if g.number == 5:
            continue
        for board, _, _, _ in positions([(g, played, used)], sim.roles):
            if len(board.choices) < 2:
                continue
            candidates = sorted(a.index[h] for h in board.choices)
            tie = [a.ids[i] for i in candidates if a.weights[i] == a.weights[candidates[0]]]
            camp = board.camp
            prior = (spend(used[camp], board.allies), spend(used[1-camp], board.enemies))
            base = Intervention(g, camp, prior, tie[0], tie[0])
            case, delta = choose(sim, base, tie)
            yield case, delta, len(tie)


def summary(rows):
    result = {"slots": len(rows), "ties": sum(r["tied"] for r in rows), "changed": sum(r["changed"] for r in rows),
              "no_preview": sum(r["preview"] is None for r in rows),
              "incomplete": sum(r.get("completed", 4) != 4 for r in rows)}
    for population, items in (("all", rows), ("on_change", [r for r in rows if r["changed"]])):
        by_game = defaultdict(list)
        for r in items:
            by_game[r["window"], r["match"], r["game"]].append(r)
        stats = {"games": len(by_game)}
        for k in ("preview", "next_difference", "difference", "other_series"):
            means = [(window, mid, fmean(r[k] for r in group))
                     for (window, mid, _), group in by_game.items() if all(r.get(k) is not None for r in group)]
            stats[k] = interval((mid, value) for _, mid, value in means)
            if k in ("difference", "other_series"):
                windows = interval((window, value) for window, _, value in means)
                windows["windows"] = windows.pop("series")
                stats[k + "_windows"] = windows
        result[population] = stats
    return result


def evaluate(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    rows = []
    for b in batches:
        sim = Simulation.from_batch(db, b)
        frozen = list(decisions(db, b, sim))
        counts = labels(db, [b])
        for c, scores, n in frozen:
            g = c.game
            _, peers, size = counts[g.match]
            changed = c.saved != c.hot
            if changed:
                paired = contrast(sim, c, "partners", peers, size, include_next=True)
                if paired.get("current", 0) != 0:
                    raise ValueError("同热度替换改变了当前收益")
            else:
                # 同一选择与自身比较，差额严格为零，不把它计作两次模拟。
                paired = {"next_difference": 0, "difference": 0, "other_series": 0 if size else None}
            rows.append({"game": g.id, "match": g.match, "group": g.group, "number": g.number, "window": b.key,
                         "tied": int(n > 1), "changed": int(changed),
                         "preview": fmean(scores) if scores is not None else None, **paired})
    return {"split": split, "overall": summary(rows), "slots": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
