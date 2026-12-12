"""控制单英雄热度后，检验短期同队共现能否区分同位置互换。"""

import argparse
import json
import random
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from functools import partial
from itertools import combinations

from .cohorts import cohorts, connect
from .estimates import mean
from .ownership import evaluate, paired
from .records import appearances


@dataclass(frozen=True)
class Pairs:
    total: Counter
    allied: Counter

    def __call__(self, picks, _current):
        popular, observed = 0, 0
        for side in picks:
            for a, b in combinations(side, 2):
                popular += self.total[a] * self.total[b]
                observed += self.allied[frozenset((a, b))]
        return popular, observed


def _shuffle(games, strata, rng):
    """合成负对照。在相同阵营与分路内交换，保留单局英雄互斥。"""
    for slots in strata.values():
        if len(slots) < 2:
            continue
        for _ in range(5 * len(slots)):
            (i, a), (j, b) = rng.sample(slots, 2)
            left, right = games[i][a], games[j][b]
            if left not in games[j] and right not in games[i]:
                games[i][a], games[j][b] = right, left


def build(db, batch, rng=None):
    games, strata = [], defaultdict(list)
    for i, game in enumerate(batch.reference):
        rows = appearances(db, game.id)
        if len(rows) != 10 or [r[0] for r in rows] != [1] * 5 + [2] * 5 or len({r[1] for r in rows}) != 10:
            raise ValueError(f"{game.id} 的参考出场记录不完整")
        games.append([r[1] for r in rows])
        for j, (side, _, _, lane) in enumerate(rows):
            strata[side, lane].append((i, j))
    if rng is not None:
        _shuffle(games, strata, rng)
    total, allied = Counter(), Counter()
    for heroes in games:
        total.update(heroes)
        for side in (heroes[:5], heroes[5:]):
            allied.update(frozenset(pair) for pair in combinations(side, 2))
    return Pairs(total, allied)


def placebo(db, split, draws):
    rng = random.Random(20261212)
    batches = cohorts(db, split)
    scores = []
    for _ in range(draws):
        values = [row["proposal"] for batch in batches
                  for row in paired(db, batch, partial(build, rng=rng)) if row["pairs"]]
        if values:
            scores.append(mean(values))
    return {"draws": len(scores), "mean": mean(scores), "max": max(scores, default=None)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    parser.add_argument("--shuffle", type=int, default=0, help="在参考窗口内置换搭档的次数")
    args = parser.parse_args()
    if args.shuffle < 0:
        parser.error("置换次数不得为负数")
    with closing(connect()) as db:
        result = evaluate(db, build, args.split)
        if args.shuffle:
            result["shuffled_pairs"] = placebo(db, args.split, args.shuffle)
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
