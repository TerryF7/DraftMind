"""实验 44。按此前消耗从第一手重新推完双方 BP。同窗其他场的出场只作事后标签。"""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing, nullcontext
from dataclasses import dataclass
from statistics import fmean

from . import audit
from .arena import ORDER, Arena, bits
from .cohorts import cohorts, connect
from .conditional import reference, statistics
from .contrasts import lane_reference, states
from .estimates import interval
from .records import draft
from .scenarios import occupied
from .search import decide
from .structure import assign

CHALLENGERS = ("hot", "rollout", "uct")
OPPONENTS = ("hot", "partners")


@dataclass(frozen=True)
class Simulation:
    arena: Arena
    roles: dict
    together: Counter

    @classmethod
    def from_batch(cls, db, batch):
        roles, _ = lane_reference(db, batch)
        counts = statistics(reference(db, batch))
        return cls(Arena(roles, counts.seen), roles, counts.together)

    def partners(self, pos, picks):
        """独立应答策略。选人时看己方搭档，禁用时针对对方已选英雄。"""
        camp, pick = ORDER[pos.played]
        side = camp if pick else 1 - camp
        feasible = self.arena._fits(pos.vacant[side])
        available = self.arena.choices(pos)
        if not available:
            return None

        def priority(i):
            synergy = sum(self.together[self.arena.ids[i], h] for h in picks[side])
            return bool(feasible & (1 << i)), self.arena.weights[i] + synergy

        return max(bits(available), key=priority)


def validate(game, used, path):
    """独立重查形态、跨局消耗、当局禁选与完局双方分路，不复用搜索的可行掩码。"""
    occupied(path)
    picks = ([], [])
    if len(path) > len(ORDER):
        raise ValueError("超过普通局手数")
    for (camp, pick), hero in zip(ORDER, path):
        if hero in used[camp if pick else 1 - camp] or hero not in game.roles:
            raise ValueError("行动违反跨局或参考池限制")
        if pick:
            picks[camp].append(hero)
    if any(assign(s, game.roles).status != "covered" for s in picks):
        raise ValueError("所选阵容存在分路冲突或未知分路")
    return tuple(tuple(s) for s in picks)


def play(game, used, policies, seed, budget=96, width=6, *, selector=None):
    """一局只输入参考统计与已消耗资源，策略看不到任何当局实际禁选。"""
    a = game.arena
    pos = a.start(used)
    path, picks = [], ([], [])
    while not pos.complete:
        side, pick = ORDER[pos.played]
        policy = policies[side]
        if policy == "partners":
            action = game.partners(pos, picks)
        elif selector is not None:
            action = selector(pos, side, policy, picks)
        else:
            action = decide(a, pos, policy, f"{seed}/{pos.played}", budget=budget, width=width)
        if action is None:
            if a.choices(pos):
                raise ValueError("仍有可行动作时停止推演")
            break
        pos = a.advance(pos, action)
        h = a.ids[action]
        path.append(h)
        if pick:
            picks[side].append(h)
    return tuple(path), validate(game, used, path)


def simulate(work):
    game, used, seed, budget, width = work
    trials = {}
    for opponent in OPPONENTS:
        for camp in (0, 1):
            for policy in CHALLENGERS:
                pair = (opponent, policy) if camp else (policy, opponent)
                result = play(game, used, pair, seed, budget, width)
                trials[opponent, camp, policy] = result
    return trials


def advantage(picks, counts, camp):
    return sum(counts[h] for h in picks[camp]) - sum(counts[h] for h in picks[1-camp])


def score(trials, opponent, policy, reference_counts, future, size):
    """同一真实开局下轮流控制两边。必须两边都完成才报告热度，失败另报。"""
    pair = [trials[opponent, camp, policy] for camp in (0, 1)]
    ok = sum(len(path) == len(ORDER) for path, _ in pair)
    result = {"completed": ok, "reference": None, "other_series": None}
    if ok == 2:
        for field, counts, denominator in (("reference", reference_counts, 1), ("other_series", future, size)):
            if denominator:
                result[field] = fmean(advantage(picks, counts, camp) / denominator
                                      for camp, (_, picks) in enumerate(pair))
    return result


def summary(rows):
    result = {"games": len(rows), "traces_per_policy": len(rows) * 2}
    for label in CHALLENGERS:
        measures = {"completed": sum(r[label]["completed"] for r in rows)}
        for k in ("reference", "other_series"):
            measures[k] = interval((r["match"], r[label][k]) for r in rows)
            if label != "hot":
                paired = [r for r in rows if r[label][k] is not None and r["hot"][k] is not None]
                measures[k + "_gain"] = interval((r["match"], r[label][k] - r["hot"][k]) for r in paired)
                grouped = interval((r["window"], r[label][k] - r["hot"][k]) for r in paired)
                grouped["windows"] = grouped.pop("series")
                measures[k + "_windows"] = grouped
        result[label] = measures
    return result


def run_window(db, batch, budget, width, seed, pool):
    game = Simulation.from_batch(db, batch)
    a = game.arena
    # 相同参考期和可用池只模拟一次，不给相同开局抽多次再择优。
    starts, unique = {}, {}
    for g, _, used in states(db, batch):
        pools = a.start(used).pools
        starts[g.id] = pools
        unique.setdefault(pools, (game, used, f"full/{seed}/{batch.key}/{pools}", budget, width))
    results = dict(zip(unique, pool(simulate, unique.values()), strict=True))
    freq = dict(zip(a.ids, a.weights, strict=True))
    # 所有轨迹冻结后，才为本窗口构建逐场剔除的外部标签。
    labels = {g.id: Counter(h for side in draft(db, g.id).picks for h in side) for g in batch.target}
    rows = []
    for g in batch.target:
        others = [labels[x.id] for x in batch.target if x.match != g.match]
        future = sum(others, Counter())
        trials = results[starts[g.id]]
        for opponent in OPPONENTS:
            row = {"game": g.id, "match": g.match, "window": batch.key, "group": g.group,
                   "opponent": opponent, "peer_games": len(others)}
            for policy in CHALLENGERS:
                row[policy] = score(trials, opponent, policy, freq, future, len(others))
            rows.append(row)
    return rows, len(unique)


def repeat_rows(groups):
    """种子只衡量同一局面的计算波动，不增加样本数。只要任一次未完成就不计入偏好对照。"""
    rows = []
    for group in zip(*groups, strict=True):
        row = {k: v for k, v in group[0].items() if k not in CHALLENGERS}
        if any(any(r[k] != v for k, v in row.items()) for r in group):
            raise ValueError("种子间局面不一致")
        for policy in CHALLENGERS:
            results = [r[policy] for r in group]
            row[policy] = {"completed": sum(s["completed"] for s in results)}
            for k in ("reference", "other_series"):
                values = [s[k] for s in results]
                row[policy][k] = fmean(values) if None not in values else None
        rows.append(row)
    return rows


def evaluate(db, split, *, budget=96, width=6, seed=0, jobs=1, repeats=1):
    if not 1 <= jobs <= 8 or not 1 <= width <= budget or repeats < 1:
        raise ValueError("并发数须为 1–8，预算至少等于搜索宽度，重复次数须为正")
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    starts = 0
    groups = [[] for _ in range(repeats)]
    with ProcessPoolExecutor(max_workers=jobs) if jobs > 1 else nullcontext() as executor:
        for b in batches:
            for j, group in enumerate(groups):
                part, n = run_window(db, b, budget, width, seed+j, executor.map if executor else map)
                group.extend(part)
                if j == 0:
                    starts += n
    rows = repeat_rows(groups)
    overall = {}
    for op in OPPONENTS:
        scores = summary([r for r in rows if r["opponent"] == op])
        scores["traces_per_policy"] *= repeats
        for label in CHALLENGERS[1:]:
            gains = []
            for group in groups:
                changes = [r[label]["other_series"] - r["hot"]["other_series"] for r in group
                           if r["opponent"] == op and r[label]["other_series"] is not None
                           and r["hot"]["other_series"] is not None]
                gains.append(fmean(changes) if changes else None)
            scores[label]["peer_gains_by_seed"] = gains
        overall[op] = scores
    return {"split": split, "width": width, "budget": budget, "seed": seed, "repeats": repeats,
            "unique_starts": starts, "overall": overall,
            "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--budget", type=int, default=96)
    parser.add_argument("--width", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, **vars(args)), ensure_ascii=False, indent=2))
