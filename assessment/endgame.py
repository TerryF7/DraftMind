"""可见三人对三人的模拟残局，按双方各自英雄池枚举合法双选回复。"""

from dataclasses import dataclass

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .continuations import pairs
from .scenarios import scenarios


@dataclass(frozen=True)
class Reserve:
    before: int
    replies: int
    worst: int


def responses(red, blue):
    """先手取走一种形态会同时阻断蓝方其他形态，双选的封锁也按形态并集扣除。"""
    removed = [blocked_by_pick(a) | blocked_by_pick(b) for a, others in blue.items()
               for b in sorted(others) if a < b]
    result = {}
    for h, last in red.items():
        if not last:
            continue
        replies = [len(last - mask) for mask in removed if h not in mask]
        if not replies:
            return {}
        result[h] = Reserve(len(last), len(replies), min(replies))
    return result


def boards(db, split):
    for case in scenarios(db, split, turn=17):
        ctx = case.context
        blue_context = ctx.model_copy(update={"legal_heroes": list(case.opposing_pool)})
        red, blue = pairs(ctx, "red"), pairs(blue_context, "blue")
        if red is None or blue is None:
            yield case, {}, "missing_or_conflict"
        elif not any(red.values()):
            yield case, {}, "no_pair"
        else:
            result = responses(red, blue)
            yield case, result, "ok" if result else "no_reply"
