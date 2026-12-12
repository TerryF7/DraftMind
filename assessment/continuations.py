"""给定已选三人和一个练习候选池，枚举仍能补足五路的两人组合。"""

from itertools import combinations

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .objectives import visible_lanes
from .structure import assign


def pairs(context, side):
    visible, counts = visible_lanes(context, side)
    if len(visible) != 3:
        raise ValueError("需要三名已选英雄")
    if assign(visible, counts).status != "covered":
        return None
    result = {h.id: set() for h in context.legal_heroes}
    for a, b in combinations(result, 2):
        if b in blocked_by_pick(a):
            continue
        if assign((*visible, a, b), counts).status == "covered":
            result[a].add(b)
            result[b].add(a)
    return result


def preferred(pool):
    return min(pool, key=lambda h: (-pool[h], int(h)))


def after(pool, first):
    blocked = blocked_by_pick(first)
    return {h: n for h, n in pool.items() if h not in blocked}
