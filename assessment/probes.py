"""用相同英雄池构造末选的顺序扰动和换位对照。"""

from dataclasses import dataclass, replace

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .objectives import finishers
from .scenarios import Scenario, scenarios


@dataclass(frozen=True)
class Task:
    label: str
    case: Scenario


def reverse(case):
    ctx = case.context
    return replace(case, context=ctx.model_copy(update={"legal_heroes": ctx.legal_heroes[::-1]}))


def _switch(case, first):
    """蓝禁和红选都排除红方此前已选。跳过多形态，交换后两题候选完全一致。"""
    context = case.context
    for i, ban in enumerate(context.history):
        if ban.side != "blue" or ban.kind != "ban" or not ban.lanes:
            continue
        if len(blocked_by_pick(ban.hero_id)) > 1:
            continue
        for j, pick in enumerate(context.history):
            if pick.side != "red" or pick.kind != "pick" or len(blocked_by_pick(pick.hero_id)) > 1:
                continue
            history = context.history.copy()
            for slot, source in [(i, pick), (j, ban)]:
                history[slot] = history[slot].model_copy(update={
                    "hero_id": source.hero_id, "hero": source.hero, "roles": source.roles, "lanes": source.lanes,
                })
            changed = context.model_copy(update={"history": history})
            second = finishers(changed)
            if second and len(second) >= 3 and not second.intersection(first):
                return replace(case, context=changed)
    return None


def experiments(db, split):
    tasks, excluded = [], {}
    for case in scenarios(db, split):
        possible = finishers(case.context)
        if possible is None or len(possible) < 3 or len(possible) == len(case.frequency):
            excluded[case.game.id] = "missing_or_conflict" if possible is None else "no_contrast"
            continue
        tasks.extend([Task("original", case), Task("reverse", reverse(case))])
        changed = _switch(case, possible)
        if changed is not None:
            tasks.append(Task("switch", changed))
    return tasks, excluded
