"""实验 21。用条件对数损失评估可补位英雄的历史选择偏好。"""

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from statistics import fmean

from .cohorts import cohorts, connect
from .estimates import interval, mean
from .masking import masks
from .records import appearances


@dataclass(frozen=True)
class Counts:
    seen: Counter
    camps: tuple[Counter, Counter]
    together: Counter


def reference(db, batch, *, include=None):
    records, strata = [], defaultdict(list)
    for game in batch.reference:
        if include is not None and game.match not in include:
            continue
        i = len(records)
        rows = appearances(db, game.id)
        if len(rows) != 10 or [a[0] for a in rows] != [1] * 5 + [2] * 5:
            raise ValueError("参考期阵容缺失")
        records.append([a[1] for a in rows])
        for j, (camp, _, _, role) in enumerate(rows):
            strata[camp, role].append((i, j))
    return records, list(strata.values())


def statistics(source, rng=None):
    games, slots = source
    if rng:
        games = [record[:] for record in games]
        for positions in slots:
            if len(positions) < 2:
                continue
            for _ in range(len(positions) * 5):
                (i, a), (j, b) = rng.sample(positions, 2)
                if games[i][a] not in games[j] and games[j][b] not in games[i]:
                    games[i][a], games[j][b] = games[j][b], games[i][a]
    return from_games(games)


def from_games(games):
    counts = Counts(Counter(), (Counter(), Counter()), Counter())
    for game in games:
        counts.seen.update(game)
        for camp, side in enumerate((game[:5], game[5:])):
            counts.camps[camp].update(side)
            counts.together.update((a, b) for a in side for b in side if a != b)
    return counts


def distributions(board, counts):
    # 先给每个可行候选一次平滑。每名队友额外提供一个条件分布，
    # 没有搭档记录时该分布完全退回热度。用算术平均避免重复相乘。
    ids = board.choices

    def frequency(histogram):
        denom = sum(histogram[h] + 1 for h in ids)
        return {h: (histogram[h] + 1) / denom for h in ids}

    base = frequency(counts.seen)
    camp = frequency(counts.camps[board.camp])
    weighted = base.copy()
    for ally in board.allies:
        hits = {h: counts.together[ally, h] for h in ids}
        total = sum(hits.values()) + 1
        for h in ids:
            weighted[h] += (hits[h] + base[h]) / total
    return {"popularity": base, "camp": camp,
            "allies": {h: weighted[h] / (len(board.allies) + 1) for h in ids}}


def game_metrics(samples, counts):
    values = defaultdict(list)
    for sample in samples:
        if sample.reason is not None:
            continue
        predictions = distributions(sample.board, counts)
        losses = {label: -math.log(p[sample.hidden]) for label, p in predictions.items()}
        values[sample.board.game.id].append(losses)
    return {game: {k: fmean(point[k] for point in group) for k in group[0]} for game, group in values.items()}


def summarize(rows):
    return {
        "games": len(rows), "slots": sum(r["eligible"] for r in rows),
        "excluded": sum((Counter(r["excluded"]) for r in rows), Counter()),
        **{key: interval((r["match"], r.get(key)) for r in rows)
           for key in ("popularity", "camp", "allies", "gain", "gain_camp")},
    }


def evaluate(db, split, draws=0):
    data, rows = [], []
    for batch in cohorts(db, split):
        samples = list(masks(db, batch))
        history = reference(db, batch)
        data.append((history, samples))
        scores = game_metrics(samples, statistics(history))
        skipped = defaultdict(Counter)
        for q in samples:
            if q.reason:
                skipped[q.board.game.id][q.reason] += 1
        for g in batch.target:
            reasons = skipped[g.id]
            row = {"game": g.id, "match": g.match, "league": batch.league, "group": g.group,
                   "eligible": 10 - reasons.total(), "excluded": reasons}
            if g.id in scores:
                loss = scores[g.id]
                row.update(**loss, gain=loss["popularity"] - loss["allies"],
                           gain_camp=loss["camp"] - loss["allies"])
            rows.append(row)
    rng = random.Random(20261212)
    controls = []
    for _ in range(draws):
        differences = [v["popularity"] - v["allies"] for history, samples in data
                       for v in game_metrics(samples, statistics(history, rng)).values()]
        if differences:
            controls.append(fmean(differences))
    return {"overall": summarize(rows), "shuffled": {"n": len(controls), "mean": mean(controls),
                                                    "max": max(controls, default=None)},
            **{f"by_{k}": {v: summarize([r for r in rows if r[k] == v])
                           for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
            "games": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    parser.add_argument("--shuffle", type=int, default=0)
    args = parser.parse_args()
    if args.shuffle < 0:
        parser.error("置换次数不能为负")
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split, args.shuffle), indent=2, ensure_ascii=False))
