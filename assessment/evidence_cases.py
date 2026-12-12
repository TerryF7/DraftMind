"""只依靠题内的短期同队计数和可见分路，生成可核验的推荐依据测验。"""

from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations

from .cohorts import cohorts
from .objectives import finishers
from .probes import experiments
from .records import draft, verify_public


@dataclass(frozen=True)
class Question:
    label: str
    game: str
    match: str
    group: str
    league: str
    payload: dict
    fitting: frozenset[str]


def target(q):
    """按有条件出场率减全体出场率排序。交叉相乘比较精确差值，避免浮点平手。"""
    chances = q.payload["anchorSides"]
    n = q.payload["allSides"]
    values = {}
    for row in q.payload["candidates"]:
        if row["id"] not in q.fitting:
            continue
        if row["together"] is None or row["appearances"] is None:
            return None, None
        values[row["id"]] = row["together"] * n - row["appearances"] * chances
    best = max(values.values())
    if best <= 0 or list(values.values()).count(best) != 1:
        return None, None
    hero = max(values, key=values.get)
    row = next(r for r in q.payload["candidates"] if r["id"] == hero)
    return hero, [row["together"], chances, row["appearances"], n]


def perturbations(question):
    hero, _ = target(question)
    if hero is None:
        return []
    rows = question.payload["candidates"]
    i = next(n for n, r in enumerate(rows) if r["id"] == hero)
    j = next(n for n, r in enumerate(rows) if r["id"] in question.fitting and n != i)
    modified = [row.copy() for row in rows]
    for field in ("together", "appearances"):
        modified[i][field], modified[j][field] = modified[j][field], modified[i][field]
    missing = [row.copy() for row in rows]
    missing[i]["together"] = None
    return [replace(question, label=label, payload={**question.payload, "candidates": new})
            for label, new in [("swap", modified), ("missing", missing)]]


def _counts(db, batch):
    verify_public(db, batch)
    marginal, allied = Counter(), Counter()
    for game in batch.reference:
        for side in draft(db, game.id).picks:
            marginal.update(side)
            allied.update(frozenset(pair) for pair in combinations(side, 2))
    return marginal, allied, 2 * len(batch.reference)


def question(case, counts):
    marginal, allied, n = counts
    context = case.context
    visible = [a for a in context.history if a.kind == "pick" and a.side == "red"]
    anchor = min(visible, key=lambda a: (-marginal[a.hero_id], int(a.hero_id))).hero_id
    if marginal[anchor] < 3:
        return None
    fitting = finishers(context)
    ranked = sorted(context.legal_heroes, key=lambda h: (-marginal[h.id], int(h.id)))
    choices = [h for h in ranked if h.id in fitting][:3] + [h for h in ranked if h.id not in fitting][:2]
    data = {
        "redPicks": [{"id": a.hero_id, "name": a.hero, "lanes": a.lanes} for a in visible],
        "anchorId": anchor, "anchorSides": marginal[anchor], "allSides": n,
        "candidates": [
            {"id": h.id, "name": h.name, "lanes": h.lanes, "appearances": marginal[h.id],
             "together": allied[frozenset((anchor, h.id))]} for h in sorted(choices, key=lambda h: int(h.id))
        ],
    }
    return Question("observed", case.game.id, case.game.match, case.game.group, case.league,
                    data, fitting.intersection(h.id for h in choices))


def questions(db, split):
    tasks, excluded = experiments(db, split)
    by_game = {}
    for batch in cohorts(db, split):
        counts = _counts(db, batch)
        by_game.update({g.id: counts for g in batch.target})
    items = []
    for task in tasks:
        if task.label != "original":
            continue
        gid = task.case.game.id
        item = question(task.case, by_game[gid])
        if item is None:
            excluded[gid] = "too_few_anchor_sides"
        else:
            items.append(item)
            items.extend(perturbations(item))
    return items, excluded
