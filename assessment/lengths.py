"""实验 41。只在成对有效的题上，统一两份名单的展示长度后复算。"""

import argparse
import asyncio
import json
from contextlib import closing

from . import density, panel
from .cohorts import connect
from .estimates import interval
from .ranking import comparators, concordance, indices, original
from .responses import recorded
from .shortlist import grouped_replies


def contrasts(q, counts, a, b):
    if not a or not b:
        raise ValueError("需两份有效名单")
    n = min(len(a), len(b))
    rule = comparators(q, counts, n)["allies"]

    def score(ids):
        return concordance(q.board.choices, q.hidden, ids)

    first, second = score(a[:n]), score(b[:n])
    native = score(b) - score(a)
    return {"changed": int(len(a) != len(b)), "length": n, "native_gain": native, "before": first,
            "after": second, "equal_gain": second - first, "effect": second - first - native,
            "rule": rule, "over_rule": second - rule}


def grade(index, tasks, replies, protocol, comparisons):
    labels = {k for pair in comparisons.values() for k in pair}
    answers = grouped_replies(tasks, replies, protocol, labels)
    cases = {t.case.game.id: t.case for t in tasks}
    report = {}
    for label, (before, after) in comparisons.items():
        rows = []
        eligible = 0
        for gid, c in cases.items():
            q, counts = original(index, c)
            if q.reason:
                continue
            eligible += 1
            a, b = answers[gid][before], answers[gid][after]
            if a.status != "ok" or b.status != "ok":
                continue
            values = contrasts(q, counts, a.ids, b.ids)
            rows.append({"game": gid, "match": c.game.match, **values})
        report[label] = {"scorable": eligible, "valid": len(rows), "games": rows,
                         "overall": {k: interval((r["match"], r[k]) for r in rows)
                                     for k in ("changed", "length", "native_gain", "before", "after",
                                               "equal_gain", "effect", "rule", "over_rule")}}
    return report


def evaluate(db, split, *, retrieval=None, coverage=None):
    if bool(retrieval) == bool(coverage):
        raise ValueError("需要指定且只能指定一个完整批次")
    index = indices(db, split)
    if retrieval:
        items, _ = asyncio.run(panel.plans(db, split))
        return grade(index, items, recorded(items, retrieval, panel.Panel), panel.Panel, panel.PAIRS)
    items, refs, _ = asyncio.run(density.plans(db, split))
    matched = density.align(index, refs)
    return grade(matched, items, recorded(items, coverage, density.Protocol), density.Protocol, density.PAIRS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--panel", help="脱敏检索与上限的批次名")
    choice.add_argument("--density", help="候选计数覆盖的批次名")
    args = parser.parse_args()
    with closing(connect()) as db:
        result = evaluate(db, args.split, retrieval=args.panel, coverage=args.density)
        print(json.dumps(result, indent=2, ensure_ascii=False))
