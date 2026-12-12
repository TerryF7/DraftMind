"""实验 38。移除当前对阵双方的参考比赛，与等量删除其他系列赛配对。"""

import argparse
import json
import math
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import replace
from itertools import combinations, groupby
from statistics import fmean

from .cohorts import cohorts, connect
from .conditional import distributions, reference, statistics
from .contrasts import lane_reference, states
from .estimates import interval
from .masking import positions
from .records import roster_coverage


def omissions(batch, game):
    teams = {game.blue, game.red}
    lengths = Counter(g.match for g in batch.reference)
    own = {g.match for g in batch.reference if teams & {g.blue, g.red}}
    if not own:
        return own, []
    size = sum(lengths[k] for k in own)
    alternatives = [set(group) for group in combinations(sorted(lengths.keys() - own), len(own))
                    if sum(lengths[k] for k in group) == size]
    return own, alternatives


def compare(db, batch, games, held):
    """仅从其他系列赛重建先验与可补位池。两种分布的公共概率在对数比中约去。"""
    keep = {g.match for g in batch.reference} - held
    if not keep:
        raise ValueError("移除双方后没有参考系列赛")
    counts = statistics(reference(db, batch, include=keep))
    lanes, _ = lane_reference(db, batch, include=keep)
    values = defaultdict(list)
    for board, hidden, *_ in positions(games, lanes):
        gain = None
        if hidden in board.choices:
            p = distributions(board, counts)
            gain = math.log(p["allies"][hidden] / p["popularity"][hidden])
        values[board.game.id].append(gain)
    if any(len(v) != 10 for v in values.values()):
        raise ValueError("需完整核算十个位置")
    return {gid: (sum(x is not None for x in diffs), fmean(x or 0.0 for x in diffs))
            for gid, diffs in values.items()}


def measure(db, batch):
    participants = roster_coverage(db, batch)
    seen = {g.id: sum(participants[2*i:2*i+2]) for i, g in enumerate(batch.target)}
    for _, group in groupby(batch.target, key=lambda g: g.match):
        series = tuple(group)
        games = list(states(db, replace(batch, target=series)))
        own, others = omissions(batch, series[0])
        original = compare(db, batch, games, set())
        cold = compare(db, batch, games, own) if own else original
        controls = [compare(db, batch, games, other) for other in others]
        for g in series:
            covered, baseline = original[g.id]
            kept, value = cold[g.id]
            row = {
                "game": g.id, "match": g.match, "league": batch.league, "group": g.group,
                "window": batch.key, "seen": seen[g.id], "omitted": len(own), "controls": len(controls),
                "covered": covered, "kept": kept, "full": baseline, "cold": value,
            }
            if controls:
                control = fmean(v[g.id][1] for v in controls)
                row.update(cold_matched=value, other=control, team_gap=control - value,
                           slot_gap=fmean(v[g.id][0] for v in controls) - kept)
            yield row


def summary(rows):
    stats = {k: interval((r["match"], r.get(k)) for r in rows)
             for k in ("full", "cold", "cold_matched", "other", "team_gap", "slot_gap")}
    for key in ("cold", "team_gap"):
        windows = interval((r["window"], r.get(key)) for r in rows)
        windows["windows"] = windows.pop("series")
        stats[key + "_windows"] = windows
    return {"slots": len(rows) * 10, "covered": sum(r["covered"] for r in rows),
            "kept": sum(r["kept"] for r in rows), "no_prior_games": sum(not r["omitted"] for r in rows),
            "unmatched": sum(bool(r["omitted"]) and not r["controls"] for r in rows), **stats}


def evaluate(db, split):
    rows = [r for batch in cohorts(db, split) for r in measure(db, batch)]
    return {"split": split, "overall": summary(rows),
            **{f"by_{key}": {k: summary([r for r in rows if r[key] == k])
                             for k in sorted({r[key] for r in rows})} for key in ("group", "seen", "window")},
            "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), indent=2, ensure_ascii=False))
