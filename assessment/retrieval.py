"""实验 33。离线复查工作台在冻结参考期内真正能检索到的统计。"""

import argparse
import json
from collections import Counter
from contextlib import closing
from datetime import date

from bpmind.tools.bp_relations import current_relations
from data.kpl_dataset.release.bp_history import load_history

from .audit import coverage
from .cohorts import cohorts, connect
from .continuations import pairs
from .objectives import finishers
from .records import draft, verify_public
from .scenarios import scenarios


def history(db, batch):
    verify_public(db, batch)
    since, cutoff = batch.reference[0].start[:10], batch.target[0].start[:10]
    ids = tuple(sorted({g.match for g in batch.reference}))
    source = load_history(start=date.fromisoformat(since), before=date.fromisoformat(cutoff),
                          league_id=batch.league, match_ids=ids)
    available = {d.game_id for d in source.drafts} if source else set()
    if not available or not available <= {g.id for g in batch.reference}:
        raise ValueError("检索范围为空或超出冻结窗口")
    # 仅用纳入的局号，从无序集合独立核对每一条 partner 计数。
    sides = []
    games = [g for g in batch.reference if g.id in available]
    for game in games:
        for side, heroes in zip((game.blue, game.red), draft(db, game.id).picks, strict=True):
            sides.append((side, game.match, game.start[:10], set(heroes)))
    scope = {"leagueId": batch.league, "start": since, "before": cutoff, "matchIds": list(ids)}
    return scope, sides, coverage(db, games)


def check(row, sides, anchors, candidates):
    if row["turns"] or len(row["anchorIds"]) != 1 or len(row["heroIds"]) != 1:
        raise ValueError("搭档应为单人无序集合")
    a, h = row["anchorIds"][0], row["heroIds"][0]
    if h not in candidates or a not in anchors or a == h:
        raise ValueError("搭档不属于当前题面")
    focus = [s for s in sides if a in s[3]]
    hits = [s for s in focus if h in s[3]]
    total = sum(h in s[3] for s in sides)
    if not hits:
        raise ValueError("搭档没有参考记录")
    expected = {
        "hits": len(hits), "opportunities": len(focus), "baseHits": total, "baseOpportunities": len(sides),
        "teams": len({s[0] for s in hits}), "series": len({s[1] for s in hits}),
        "lastSeen": max(s[2] for s in hits), "differencePp": round(100 * (len(hits) / len(focus) - total / len(sides)), 2),
    }
    if any(row[k] != v for k, v in expected.items()):
        raise ValueError("搭档统计与同一批选人集合不符")
    return h


def examine(case, ref, sides):
    data = case.context.model_dump(by_alias=True)
    data["bpReference"] = {**ref, "decisionDate": case.game.start[:10]}
    ctx = type(case.context).model_validate(data)
    result = current_relations(ctx)
    if (not result or "error" in result or result["games"] * 2 != len(sides)
            or any(result[k] != ref[k] for k in ("start", "before", "leagueId"))
            or not result["limitedSeries"]):
        raise ValueError("工作台检索范围与参考集不一致")
    side = "red" if ctx.kind == "ban" else ctx.side
    anchors = {a.hero_id for a in ctx.history if a.side == side and a.kind == "pick"}
    candidates = {h.id for h in ctx.legal_heroes}
    groups = Counter(row["kind"] for row in result["rows"])
    suggested = {check(row, sides, anchors, candidates) for row in result["rows"] if row["kind"] == "partner"}
    if ctx.turn == 20:
        possible = finishers(ctx)
    else:
        graph = pairs(ctx, side)
        possible = {h for h, v in graph.items() if v} if graph else None
    return {
        "game": case.game.id, "match": case.game.match, "league": case.league,
        "rows": groups.total(), "partner_rows": groups["partner"], "ordered_rows": groups.total() - groups["partner"],
        "with_partner": int(bool(suggested)), "viable": len(possible) if possible else 0,
        "usable": len(suggested & possible) if possible else 0,
    }


def summary(rows):
    return {
        "games": len(rows), "nonempty": sum(bool(r["rows"]) for r in rows),
        "eligible": sum(bool(r["viable"]) for r in rows),
        "any_usable": sum(bool(r["usable"]) for r in rows),
        **{k: sum(r[k] for r in rows) for k in ("partner_rows", "ordered_rows", "with_partner", "viable", "usable")},
    }


def evaluate(db, split):
    refs, source = {}, []
    for b in cohorts(db, split):
        scope, sides, stats = history(db, b)
        source.append({"key": b.key, "total": len(b.reference), "included": stats["games"],
                       "exact": stats["exact"], "actions": stats["actions"]})
        refs.update({g.id: (scope, sides) for g in b.target})
    output = {}
    for turn in (16, 17, 18, 20):
        rows = [examine(c, *refs[c.game.id]) for c in scenarios(db, split, turn)]
        output[turn] = {"overall": summary(rows), "games": rows}
    return {"split": split, "reference": source, "turns": output}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
