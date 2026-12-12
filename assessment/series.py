"""实验 49。在同一末选只改变一次消耗，重新推演未来逐局 BP，核对静态储备能否兑现。"""

import argparse
import json
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from statistics import fmean

from data.kpl_dataset.release.bp_history import blocked_by_pick

from . import audit
from .arena import ORDER
from .bottleneck import after_own_picks, floors, options
from .cohorts import Game, cohorts, connect
from .contrasts import states
from .estimates import interval
from .full_draft import OPPONENTS, Simulation, play
from .masking import positions
from .peer_search import labels


def spend(used, selected):
    groups = [blocked_by_pick(h) for h in selected]
    if len(set(groups)) != len(groups) or any(not group.isdisjoint(used) for group in groups):
        raise ValueError("同队重复使用英雄资源")
    return used.union(*groups)


@dataclass(frozen=True)
class Intervention:
    game: Game
    camp: int
    used: tuple[frozenset, frozenset]
    hot: str
    saved: str
    planned_gain: int | None = None

    @property
    def remaining(self):
        return 5 - self.game.number


def interventions(db, batch, game):
    """在真实终局遮一人的同一可补位池中，冻结受影响的题目。没有读取下一局禁选。"""
    a = game.arena
    for g, played, used in states(db, batch):
        if g.number == 5:
            continue
        start = a.start(used)
        for board, _, _, _ in positions([(g, played, used)], game.roles):
            if len(board.choices) < 2:
                continue
            camp = board.camp
            supply = after_own_picks(a, start.pools[camp], board.allies)
            scores = floors(a, supply, 5-g.number, a.mask(board.choices))
            hot, _, saved = options(a, scores)
            if hot == saved:
                continue
            prior = (spend(used[camp], board.allies), spend(used[1-camp], board.enemies))
            yield Intervention(g, camp, prior, a.ids[hot], a.ids[saved], scores[saved] - scores[hot])


def continuation(sim, case, first, opening_camp, opponent, *, one_game=False):
    """下标 0 是做决策的战队，开局阵营交替。下一局只继承双方自己的选用消耗。"""
    if first not in (case.hot, case.saved) or opening_camp not in (0, 1) or opponent not in OPPONENTS:
        raise ValueError("跨局对照条件不符")
    played = [spend(case.used[0], (first,)), case.used[1]]
    teams = [[], []]
    for step in range(1 if one_game else case.remaining):
        own_camp = (opening_camp + step) % 2
        order = (own_camp, 1-own_camp)
        pools = tuple(played[t] for t in order)
        policies = tuple(("hot", opponent)[t] for t in order)
        path, picks = play(sim, pools, policies, 0)
        if len(path) != len(ORDER):
            return None
        for t, ids in zip(order, picks, strict=True):
            played[t] = spend(played[t], ids)
            teams[t].append(ids)
    return tuple(tuple(games) for games in teams)


def outcome(teams, first, weights):
    own, opponent = teams
    current = weights[first]
    later = [weights[h] for side in own for h in side]
    other = sum(weights[h] for side in opponent for h in side)
    return {"current": current, "minimum": min(later), "later": sum(later), "total": current + sum(later),
            "difference": current + sum(later) - other}


def contrast(sim, case, opponent, peers, size, *, include_next=False):
    """先在相同换边条件下做差，再把两种开局取平均。任一条未完成则不比较分值。"""
    paths = [(continuation(sim, case, case.hot, camp, opponent),
              continuation(sim, case, case.saved, camp, opponent)) for camp in (0, 1)]
    result = {"completed": sum(p is not None for pair in paths for p in pair)}
    if result["completed"] != 4:
        return result
    reclaimed, changes = [], defaultdict(list)
    weights = dict(zip(sim.arena.ids, sim.arena.weights, strict=True))
    for original, alternative in paths:
        reclaimed.append(int(any(case.hot in side for side in alternative[0])))
        left = outcome(original, case.hot, weights)
        right = outcome(alternative, case.saved, weights)
        for k in left:
            changes[k].append(right[k] - left[k])
        if include_next:
            changes["next_difference"].append(
                outcome(tuple(side[:1] for side in alternative), case.saved, weights)["difference"]
                - outcome(tuple(side[:1] for side in original), case.hot, weights)["difference"])
        if size:
            now = outcome(original, case.hot, peers)
            changed = outcome(alternative, case.saved, peers)
            changes["other_series"].append((changed["difference"] - now["difference"]) / size)
    return {**result, "reclaimed": fmean(reclaimed), **{k: fmean(v) for k, v in changes.items()}}


def summary(rows):
    by_game = defaultdict(list)
    for r in rows:
        by_game[r["window"], r["match"], r["game"]].append(r)
    result = {"slots": len(rows), "games": len(by_game), "traces": 4 * len(rows),
              "completed": sum(r["completed"] for r in rows)}
    for k in ("planned_gain", "reclaimed", "current", "minimum", "later", "total", "difference", "other_series"):
        means = [(window, mid, fmean(r[k] for r in group))
                 for (window, mid, _), group in by_game.items() if all(k in r for r in group)]
        result[k] = interval((mid, value) for _, mid, value in means)
        if k in ("minimum", "total", "other_series"):
            grouped = interval((window, value) for window, _, value in means)
            grouped["windows"] = grouped.pop("series")
            result[k + "_windows"] = grouped
    return result


def evaluate(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    rows = []
    for b in batches:
        sim = Simulation.from_batch(db, b)
        frozen = list(interventions(db, b, sim))
        counts = labels(db, [b])
        for case in frozen:
            g = case.game
            _, peers, size = counts[g.match]
            for opponent in OPPONENTS:
                row = {"game": g.id, "match": g.match, "window": b.key, "camp": case.camp, "number": g.number,
                       "opponent": opponent, "group": g.group, "planned_gain": case.planned_gain}
                rows.append({**row, **contrast(sim, case, opponent, peers, size)})
    return {"split": split, "overall": {p: summary([r for r in rows if r["opponent"] == p]) for p in OPPONENTS},
            "slots": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
