"""实验 03。两边的十名英雄都有参考记录时，检查能否分别覆盖五路。"""

from itertools import permutations

from .contrasts import LANES, run

ASSIGNMENTS = tuple(permutations(LANES))


def strict(picks, counts):
    if not all(h in counts for side in picks for h in side):
        return None
    return sum(any(all(lane in counts[hero] for hero, lane in zip(side, ordering, strict=True))
                   for ordering in ASSIGNMENTS) for side in picks)


if __name__ == "__main__":
    run(strict)
