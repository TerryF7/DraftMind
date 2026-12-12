"""短期英雄池中的 20 手推演。只从可见前缀出发，后续每一步都重新计算。"""

from dataclasses import dataclass
from functools import lru_cache

from data.kpl_dataset.release.bp_history import TURNS, blocked_by_pick

from .conditional import reference, statistics
from .contrasts import LANES, lane_reference
from .scenarios import occupied

# 2026 KPL，2026-01-14 公告的 6 月版第 6 节。手次及形态与工作台共用规则口径。
# https://pvp.qq.com/web201706/newsdetail.shtml?tid=792782
ORDER = tuple((side - 1, kind == "pick") for side, kind in TURNS)
ALL = (1 << len(LANES)) - 1


def bits(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask ^= low


@lru_cache(maxsize=8192)
def cover(vacant, lanes):
    """保留所有能兼容已选英雄的空位集合，避免过早确定摇摆位。"""
    return tuple(sorted({m ^ (1 << i) for m in vacant for i in bits(m & lanes)}))


@dataclass(frozen=True, slots=True)
class Position:
    played: int
    pools: tuple[int, int]
    vacant: tuple[tuple[int, ...], tuple[int, ...]]
    value: int = 0  # 本次推演新选英雄的参考出场数之和，蓝减红。

    @property
    def complete(self):
        return self.played == len(ORDER)


class Arena:
    """每个参考窗口独立编号。低位表示参考期出场较多，同分按英雄 ID。"""

    def __init__(self, roles, frequency):
        self.ids = tuple(sorted(roles, key=lambda h: (-frequency[h], int(h))))
        self.index = {h: i for i, h in enumerate(self.ids)}
        self.weights = tuple(frequency[h] for h in self.ids)
        self.lanes = tuple(sum(1 << i for i, role in enumerate(LANES) if roles[h].get(role, 0))
                           for h in self.ids)
        if not self.ids or min(self.weights) < 1 or not all(self.lanes):
            raise ValueError("推演池需要完整的分路与正出场数")
        self.block = tuple(self.mask(blocked_by_pick(h)) for h in self.ids)
        self.all = (1 << len(self.ids)) - 1
        self.fitting = tuple(sum(1 << i for i, lanes in enumerate(self.lanes) if lanes & available)
                             for available in range(ALL + 1))
        self.failure = 5 * max(self.weights) + 1

    @classmethod
    def from_batch(cls, db, batch):
        return cls(lane_reference(db, batch)[0], statistics(reference(db, batch)).seen)

    def mask(self, heroes):
        return sum(1 << self.index[h] for h in set(heroes) if h in self.index)

    def start(self, used=((), ()), prefix=()):
        if len(prefix) > len(ORDER) or len(used) != 2:
            raise ValueError("开局条件不完整")
        unavailable = occupied(prefix)
        pools = tuple(self.all & ~self.mask(unavailable.union(spent)) for spent in used)
        slots = [(ALL,), (ALL,)]
        for (side, pick), hero in zip(ORDER, prefix):
            if hero in used[side if pick else 1 - side]:
                raise ValueError("前缀违反跨局消耗")
            if pick:
                if hero not in self.index:
                    return None
                slots[side] = cover(slots[side], self.lanes[self.index[hero]])
                if not slots[side]:
                    return None
        return Position(len(prefix), pools, tuple(slots))

    def choices(self, pos):
        """合法练习池。选人另要求能分路，剩两路时还需保留至少一个可配搭档。"""
        if pos.complete:
            return 0
        side, pick = ORDER[pos.played]
        if not pick:
            return pos.pools[1 - side]
        vacant = pos.vacant[side]
        pool = pos.pools[side]
        candidates = pool & self._fits(vacant)
        if vacant[0].bit_count() != 2:
            return candidates
        return sum(1 << i for i in bits(candidates)
                   if self._fits(cover(vacant, self.lanes[i])) & pool & ~self.block[i])

    def _fits(self, vacant):
        combined = 0
        for m in vacant:
            combined |= m
        return self.fitting[combined]

    def advance(self, pos, i):
        if i < 0 or i >= len(self.ids) or not self.choices(pos) & (1 << i):
            raise ValueError("行动不在当前练习池内")
        return self.after_choice(pos, i)

    def after_choice(self, pos, i):
        """仅供已从 choices 中选出行动的搜索使用。"""
        side, pick = ORDER[pos.played]
        slots, value = pos.vacant, pos.value
        if pick:
            unavailable = self.block[i]
            vacancy = cover(slots[side], self.lanes[i])
            slots = (slots[0], vacancy) if side else (vacancy, slots[1])
            value += (-1 if side else 1) * self.weights[i]
        else:
            unavailable = 1 << i
        return Position(pos.played + 1, (pos.pools[0] & ~unavailable, pos.pools[1] & ~unavailable), slots, value)

    def terminal(self, pos):
        if pos.complete:
            return pos.value
        if self.choices(pos):
            raise ValueError("非终局仍有行动")
        return self.failure if ORDER[pos.played][0] else -self.failure
