"""参考分路的匹配缺口。缺少证据和已观察到的位置冲突分开报告。"""

from dataclasses import dataclass
from functools import lru_cache

from .contrasts import LANES, run

MIN_SUPPORTED = 8


@dataclass(frozen=True)
class Assignment:
    supported: int
    deficit: int
    missing: int

    @property
    def status(self):
        if self.deficit:
            return "conflict"
        return "incomplete" if self.missing else "covered"


@lru_cache(maxsize=8192)
def _matched(options):
    """五路最多 32 种已占集合。允许跳过英雄，得到最多能一人一路的位置数。"""
    masks = {0}
    for choices in options:
        masks = masks | {used | lane for used in masks for lane in choices if not used & lane}
    return max(used.bit_count() for used in masks)


def assign(heroes, counts):
    if len(heroes) > 5 or len(set(heroes)) != len(heroes):
        raise ValueError("仅支持不超过五名不同英雄")
    choices = [tuple(1 << i for i, lane in enumerate(LANES) if counts.get(hero, {}).get(lane, 0) > 0)
               for hero in heroes]
    observed = tuple(sorted(lanes for lanes in choices if lanes))
    n = len(observed)
    return Assignment(n, n - _matched(observed), len(heroes) - n)


def compatibility(picks, counts):
    """只在同一批十人之间比较。负号使可解释的冲突越少，得分越高。"""
    sides = [assign(side, counts) for side in picks]
    if sum(side.supported for side in sides) < MIN_SUPPORTED:
        return None
    return -sum(side.deficit for side in sides)


if __name__ == "__main__":
    run(compatibility)
