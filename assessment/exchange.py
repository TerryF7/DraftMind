"""在末禁与第四次选人时，分别复算己方可延续的选择和对手损失的组合。"""

from dataclasses import dataclass

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .continuations import pairs


@dataclass(frozen=True)
class Options:
    keep: frozenset
    deny: frozenset


def edges(graph):
    return frozenset((a, b) for a, neighbors in graph.items() for b in neighbors if a < b)


def graphs(case):
    ctx = case.context
    if ctx.turn not in (16, 17):
        raise ValueError("只支持末禁和红方第四次选人")
    blue = ctx.model_copy(update={"legal_heroes": list(case.opposing_pool)})
    return pairs(ctx, "red"), pairs(blue, "blue")


def alternatives(red, blue, turn):
    """末禁只移除一个形态，选用则占据全部形态。组合按无序对计。"""
    if red is None or blue is None or not any(red.values()) or not any(blue.values()):
        return {}
    mine, theirs = edges(blue), edges(red)
    result = {}
    for hero, partners in red.items():
        if turn == 16:
            keep = frozenset(pair for pair in mine if hero not in pair)
            deny = frozenset(pair for pair in theirs if hero in pair)
        elif turn == 17:
            if not partners:
                continue
            keep = frozenset(partners)
            mask = blocked_by_pick(hero)
            deny = frozenset(pair for pair in mine if not mask.isdisjoint(pair))
        else:
            raise ValueError("不支持的手次")
        result[hero] = Options(keep, deny)
    return result
