"""用同一局中可行的跨队互换检验阵容结构指标。"""

import argparse
import json
import random
from collections import Counter, defaultdict
from contextlib import closing
from itertools import product
from typing import get_args

from bpmind.contracts import Lane
from data.kpl_dataset.release.bp_history import blocked_by_pick

from .cohorts import cohorts, connect
from .estimates import interval, mean
from .records import appearances, draft, verify_public

LANES = get_args(Lane)


def lane_reference(db, batch, *, include=None):
    verify_public(db, batch)
    if include is not None and not set(include) <= {game.match for game in batch.reference}:
        raise ValueError("分路参考不得加入窗口外系列赛")
    counts = defaultdict(Counter)
    skipped = 0
    for game in batch.reference:
        if include is not None and game.match not in include:
            continue
        seen = appearances(db, game.id)
        for side in (1, 2):
            roles = {hero: role for camp, hero, _, role in seen if side == camp}
            if set(roles.values()) != set(LANES):
                skipped += 1
                continue
            for hero, role in roles.items():
                counts[hero][role] += 1
    return dict(counts), skipped


def reviewed(db, games):
    """先形成当前局的全局 BP 排除集合，再消费本局 Pick。按队伍追踪换边。"""
    previous = defaultdict(set)
    for game in games:
        played = draft(db, game.id)
        if len({blocked_by_pick(h) for side in played.picks for h in side}) != 10:
            raise ValueError(f"{game.id} 的选用形态互斥")
        used = tuple(frozenset(previous[game.match, t]) for t in (game.blue, game.red))
        if any(used[i].intersection(played.picks[i]) for i in (0, 1)):
            raise ValueError(f"{game.id} 的全局 BP 选用约束冲突")
        issue = None
        if any(used[1-i].intersection(played.bans[i]) for i in (0, 1)):
            issue = "ban_against_spent"
        elif any(len(b) != 5 for b in played.bans):
            issue = "partial_bans"
        yield game, played, used, issue
        for team, ids in zip((game.blue, game.red), played.picks, strict=True):
            for hero in ids:
                previous[game.match, team].update(blocked_by_pick(hero))


def states(db, batch):
    """目标局要求完整禁选。只在参考期交叉检查时允许单独排除 Ban 存疑的局。"""
    for game, played, used, issue in reviewed(db, batch.target):
        if issue:
            raise ValueError(f"{game.id} 的全局 BP 禁用证据不可用 {issue}")
        yield game, played, used


def alternatives(picks, used):
    blue, red = map(frozenset, picks)
    for left, right in product(sorted(blue), sorted(red)):
        if right in used[0] or left in used[1]:
            continue
        yield left, right, (tuple(sorted(blue - {left} | {right})), tuple(sorted(red - {right} | {left})))


def diagnostic_labels(db, gid):
    rows = appearances(db, gid)
    if any({r[3] for r in rows if r[0] == side} != set(LANES) for side in (1, 2)):
        return {}
    return {hero: role for _, hero, _, role in rows}


def comparisons(db, batch, metric, shuffle=None):
    counts, skipped = lane_reference(db, batch)
    if shuffle is not None:
        # 保留英雄是否有记录及分路记录总分布，只扰乱英雄与整份记录的对应关系。
        records = list(counts.values())
        shuffle.shuffle(records)
        counts = dict(zip(counts, records, strict=True))
    rows = []
    for game, played, used in states(db, batch):
        actual = metric(played.picks, counts)
        variants = [(a, b, metric(swapped, counts)) for a, b, swapped in alternatives(played.picks, used)]
        # 选手的实际分路只在所有分数固定后作对照分层，不能传给 metric。
        labels = diagnostic_labels(db, game.id)
        all_pairs, cross, same, ties = [], [], [], []
        for a, b, score in variants:
            if score is None or actual is None:
                continue
            value = 0.5 if actual == score else int(actual > score)
            all_pairs.append(value)
            if labels:
                if labels[a] == labels[b]:
                    same.append(value)
                    ties.append(int(value == 0.5))
                else:
                    cross.append(value)
        rows.append({
            "game": game.id, "league": batch.league, "group": game.group, "match": game.match,
            "alternatives": len(variants), "scorable": len(all_pairs), "actual": actual,
            "preference": mean(all_pairs), "cross": mean(cross), "same": mean(same),
            "same_tied": mean(ties), "unique_role_labels": bool(labels),
            "supported": sum(hero in counts for side in played.picks for hero in side),
        })
    return rows, skipped


def summary(rows):
    def estimate(field):
        return interval((row["match"], row[field]) for row in rows)

    return {
        "games": len(rows), "assessed": sum(row["scorable"] > 0 for row in rows),
        "alternatives": sum(row["alternatives"] for row in rows),
        "scorable": sum(row["scorable"] for row in rows),
        "actual_scores": dict(Counter(r["actual"] for r in rows if r["actual"] is not None)),
        "supported_heroes": dict(Counter(r["supported"] for r in rows)),
        **{field: estimate(field) for field in ("preference", "cross", "same", "same_tied")},
    }


def placebo(db, batches, metric, draws):
    rng = random.Random(20261212)
    cross = []
    for _ in range(draws):
        games = [row["cross"] for batch in batches
                 for row in comparisons(db, batch, metric, rng)[0] if row["cross"] is not None]
        if games:
            cross.append(mean(games))
    return {"draws": len(cross), "mean": mean(cross), "max": max(cross, default=None)}


def evaluate(db, metric, split, draws=0):
    rows = []
    excluded = 0
    batches = cohorts(db, split)
    for batch in batches:
        games, skipped = comparisons(db, batch, metric)
        excluded += skipped
        rows.extend(games)
    return {
        "split": split, "skipped_reference_sides": excluded, "overall": summary(rows),
        "shuffled_cross": placebo(db, batches, metric, draws) if draws else None,
        **{f"by_{field}": {value: summary([r for r in rows if r[field] == value])
                           for value in sorted({r[field] for r in rows})} for field in ("league", "group")},
        "games": rows,
    }


def run(metric):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    parser.add_argument("--shuffle", type=int, default=0, help="在参考窗口内置换分路记录的次数")
    args = parser.parse_args()
    if args.shuffle < 0:
        parser.error("置换次数不得为负数")
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, metric, args.split, args.shuffle), ensure_ascii=False, indent=2))
