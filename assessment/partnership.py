"""只在同一参考窗口内比较队友共现与同时上场但分属两队的记录。"""

from collections import Counter
from fractions import Fraction
from itertools import combinations, product

from .ownership import run
from .records import draft


def teammates(picks):
    return [frozenset(pair) for side in picks for pair in combinations(side, 2)]


def build(db, batch):
    same, opposite = Counter(), Counter()
    for game in batch.reference:
        picks = draft(db, game.id).picks
        same.update(teammates(picks))
        opposite.update(frozenset(pair) for pair in product(*picks))
    # 加一平滑。精确分数防止求和次序在平手时产生极小差异。
    affinity = {key: Fraction(same[key] - opposite[key], same[key] + opposite[key] + 2)
                for key in same.keys() | opposite.keys()}

    def score(picks, _current):
        pairs = teammates(picks)
        return sum(same[key] for key in pairs), sum(affinity.get(key, 0) for key in pairs)

    return score


if __name__ == "__main__":
    run(build)
