"""实验 46。在同一可行树中，更换终局打分依据，复查最坏回复下的选择是否可迁移。"""

import argparse
import json
from collections import Counter
from contextlib import closing

from .cohorts import cohorts, connect
from .estimates import interval
from .exchange import graphs
from .minimax import boards, exact
from .records import draft
from .search import decide, sign


def decisions(arena, pos, values, seed):
    """决策时没有目标期计数。精确解同分取参考出场较多者。"""
    moves = {p: decide(arena, pos, p, seed) for p in ("hot", "rollout", "uct")}
    moves["exact"] = min(values, key=lambda i: (-sign(pos) * values[i], i))
    return moves


def residuals(scores, moves, side, size):
    if size < 1 or not set(moves.values()) <= scores.keys():
        raise ValueError("没有同窗其他场次或首手不在同一决策池")
    maximum = max(side * x for x in scores.values())
    gaps = {key: (maximum - side * scores[i]) / size for key, i in moves.items()}
    return {**gaps, **{p + "_gain": gaps["hot"] - gaps[p] for p in ("rollout", "uct", "exact")}}


def labels(db, batches, *, pairs=None):
    result = {}
    for b in batches:
        by_match = {}
        for g in b.target:
            by_match.setdefault(g.match, Counter()).update(h for side in draft(db, g.id).picks for h in side)
        for mid in by_match:
            if pairs is None:
                selected = by_match.keys() - {mid}
            elif mid in pairs:
                selected = {pairs[mid]}
                if not selected <= by_match.keys() or not selected.isdisjoint(pairs):
                    raise ValueError("复核场必须与出题场分离且在同一窗口")
            else:
                continue
            peers = sum((v for k, v in by_match.items() if k in selected), Counter())
            result[mid] = b.key, peers, sum(g.match in selected for g in b.target)
    return result


def assess(db, split, turn, *, pairs=None):
    frozen = []
    for case, arena, pos, values in boards(db, split, turn):
        if not values or (pairs is not None and case.game.match not in pairs):
            continue
        seed = f"end/0/{case.game.id}/{turn}"
        moves = decisions(arena, pos, values, seed)
        forced = any(abs(x) == arena.failure for x in values.values())
        frozen.append((case, arena, sign(pos), moves, forced))
    counts = labels(db, cohorts(db, split), pairs=pairs)
    rows, forced_games, missing = [], 0, 0
    for case, arena, side, moves, forced in frozen:
        g = case.game
        window, peers, size = counts[g.match]
        if not size:
            missing += 1
            continue
        if forced:
            forced_games += 1
            continue
        red, blue = graphs(case)
        scores = exact(arena, red, blue, turn, peer_counts=peers)
        rows.append({"game": g.id, "window": window, "match": g.match, "peer_games": size,
                     **residuals(scores, moves, side, size)})
    metrics = {}
    for p in ("hot", "rollout", "uct", "exact", "rollout_gain", "uct_gain", "exact_gain"):
        metrics[p] = interval((r["match"], r[p]) for r in rows)
        if p.endswith("_gain"):
            windows = interval((r["window"], r[p]) for r in rows)
            windows["windows"] = windows.pop("series")
            metrics[p + "_windows"] = windows
    return {"overall": metrics, "eligible": len(frozen), "no_peers": missing, "forced": forced_games, "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        output = {t: assess(db, args.split, t) for t in (16, 17)}
    print(json.dumps(output, ensure_ascii=False, indent=2))
