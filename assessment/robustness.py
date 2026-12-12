"""实验 22。固定局号、全局 BP 和阵营检查搭档信号，再逐场移除参考证据。"""

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from statistics import fmean

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .cohorts import cohorts, connect
from .conditional import distributions, from_games, game_metrics, reference, statistics
from .estimates import interval, mean
from .masking import masks
from .records import appearances, draft


@dataclass(frozen=True)
class Control:
    games: list
    strata: list
    teams: list
    excluded: list
    rounds: dict


def prepare(db, batch):
    """保留实际禁用和未来的禁用约束，只在参考期内部构造置换负对照。"""
    drafts = [draft(db, g.id) for g in batch.reference]
    teams = [((g.match, g.blue), (g.match, g.red)) for g in batch.reference]
    games, excluded = [], []
    strata = defaultdict(list)
    rounds = defaultdict(Counter)
    for i, (game, played) in enumerate(zip(batch.reference, drafts, strict=True)):
        rows = appearances(db, game.id)
        if any({r[1] for r in rows if r[0] == c + 1} != set(played.picks[c]) for c in (0, 1)):
            raise ValueError("参考期选人和阵容不一致")
        games.append([row[1] for row in rows])
        rounds[game.number].update(games[-1])
        banned = set(played.bans[0] + played.bans[1])
        blocked = [banned.copy(), banned.copy()]
        for j in range(i + 1, len(drafts)):
            if batch.reference[j].match != game.match:
                continue
            for camp, team in enumerate(teams[i]):
                other = 1 - teams[j].index(team)
                blocked[camp].update(drafts[j].bans[other])
        excluded.append(blocked)
        if len(banned) == 10:
            for j, (side, hero, _, role) in enumerate(rows):
                if len(blocked_by_pick(hero)) == 1:
                    strata[game.number, side, role].append((i, j))
    return Control(games, list(strata.values()), teams, excluded, dict(rounds))


def permute(control, rng):
    """不移动多形态英雄。相同局号的两个单方阵容属于不同系列赛。"""
    games = [x.copy() for x in control.games]
    played = defaultdict(set)
    for row, teams in zip(games, control.teams, strict=True):
        for j, h in enumerate(row):
            played[teams[j // 5]].add(h)
    for slots in control.strata:
        if len(slots) < 2:
            continue
        for _ in range(5 * len(slots)):
            (i, a), (j, b) = rng.sample(slots, 2)
            x, y = games[i][a], games[j][b]
            side = a // 5
            if y in games[i] or x in games[j]:
                continue
            if y in control.excluded[i][side] or x in control.excluded[j][side]:
                continue
            left, right = played[control.teams[i][side]], played[control.teams[j][side]]
            if y in left or x in right:
                continue
            left.remove(x)
            left.add(y)
            right.remove(y)
            right.add(x)
            games[i][a], games[j][b] = y, x
    return games


def conditioned(questions, control):
    counts = from_games(control.games)
    rows = defaultdict(list)
    for q in questions:
        if q.reason:
            continue
        board = q.board
        prior = distributions(board, counts)
        same = control.rounds.get(board.game.number, Counter())
        total = sum(same[h] for h in board.choices) + 1
        p = prior["popularity"][q.hidden]
        same_round = (p + (same[q.hidden] + p) / total) / 2
        paired = prior["allies"][q.hidden]
        rows[board.game.id].append(math.log(paired / same_round))
    return {gid: fmean(values) for gid, values in rows.items()}


def leave_one_out(db, batch):
    """每次都从头计算分路和候选，另报告所有删法都能评分的位置。"""
    matches = {g.match for g in batch.reference}
    variants = []
    for omitted in sorted(matches):
        keep = matches - {omitted}
        qs = list(masks(db, batch, include=keep))
        tally = statistics(reference(db, batch, include=keep))
        result = {}
        for q in qs:
            if q.reason is None:
                p = distributions(q.board, tally)
                result[q.board.game.id, q.hidden] = math.log(p["allies"][q.hidden] / p["popularity"][q.hidden])
        variants.append(result)
    common = set.intersection(*(set(v) for v in variants))
    gains = defaultdict(list)
    for gid, h in sorted(common):
        gains[gid].append(fmean(v[gid, h] for v in variants))
    return gains


def summary(rows):
    return {
        "permanent": sum(row["retained"] for row in rows), "initial": sum(row["eligible"] for row in rows),
        **{key: interval((r["match"], r[key]) for r in rows)
           for key in ("gain", "over_round", "drop_one", "over_shuffled")},
    }


def evaluate(db, split, draws):
    if draws < 1:
        raise ValueError("置换次数必须为正")
    rng = random.Random(20261212)
    gains, moved = [[] for _ in range(draws)], [0] * draws
    total = 0
    rows = []
    for b in cohorts(db, split):
        qs = list(masks(db, b))
        eligible = Counter(q.board.game.id for q in qs if q.reason is None)
        control = prepare(db, b)
        base = game_metrics(qs, from_games(control.games))
        strong = conditioned(qs, control)
        stable = leave_one_out(db, b)
        negative = defaultdict(list)
        total += len(control.games) * 10
        for i in range(draws):
            altered = permute(control, rng)
            moved[i] += sum(h != k for a, z in zip(altered, control.games, strict=True)
                            for h, k in zip(a, z, strict=True))
            for gid, loss in game_metrics(qs, from_games(altered)).items():
                diff = loss["popularity"] - loss["allies"]
                gains[i].append(diff)
                negative[gid].append(diff)
        for g in b.target:
            prior = base.get(g.id)
            gain = prior["popularity"] - prior["allies"] if prior else None
            rows.append({
                "game": g.id, "match": g.match, "number": g.number, "league": b.league,
                "eligible": eligible[g.id], "retained": len(stable[g.id]),
                "gain": gain, "drop_one": mean(stable[g.id]), "over_round": strong.get(g.id),
                "over_shuffled": gain - mean(negative[g.id]) if prior else None,
            })
    placebo = [fmean(draw) for draw in gains if draw]
    return {
        "overall": summary(rows), "draws": len(placebo), "shuffled_mean": mean(placebo),
        "shuffled_max": max(placebo, default=None), "moved": fmean(moved) / total,
        **{f"by_{key}": {v: summary([r for r in rows if r[key] == v])
                         for v in sorted({r[key] for r in rows})} for key in ("league", "number")},
        "games": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    parser.add_argument("--shuffle", type=int, default=100)
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split, args.shuffle), indent=2, ensure_ascii=False))
