"""从模型看到的分路证据独立复算任务可行性。"""

from .structure import assign


def visible_lanes(context, side):
    picks = [a for a in context.history if a.kind == "pick" and a.side == side]
    ids = tuple(x.hero_id for x in picks)
    counts = {a.hero_id: dict.fromkeys(a.lanes or (), 1) for a in picks}
    counts.update({hero.id: dict.fromkeys(hero.lanes, 1) for hero in context.legal_heroes})
    return ids, counts


def finishers(context):
    """空集表示池内无解。None 表示无法判断或在本手之前已经冲突。"""
    visible, counts = visible_lanes(context, context.side)
    if context.kind != "pick" or len(visible) != 4:
        raise ValueError("要求已有四名己方英雄的选择局面")
    if assign(visible, counts).status != "covered":
        return None
    return frozenset(hero.id for hero in context.legal_heroes
                     if assign((*visible, hero.id), counts).status == "covered")
