"""缩短参考期或逐场留一，复核分路和模拟末选对历史证据的依赖。"""

import argparse
import asyncio
import json
from contextlib import closing

from .cohorts import cohorts, connect
from .contrasts import diagnostic_labels, lane_reference
from .estimates import interval
from .objectives import finishers
from .probes import experiments
from .responses import collect, journal_path, key
from .scenarios import scenarios
from .structure import assign


def references(db, batch):
    matches = {g.match for g in batch.reference}
    days = sorted({g.start[:10] for g in batch.reference})
    windows = {}
    for n in (3, 2, 1):
        keep = {g.match for g in batch.reference if g.start[:10] in days[-n:]}
        windows[str(n)] = lane_reference(db, batch, include=keep)[0]
    subsets = [lane_reference(db, batch, include=matches - {m})[0] for m in sorted(matches)]
    return windows, subsets


def solutions(case, counts):
    ids = tuple(a.hero_id for a in case.context.history if a.kind == "pick" and a.side == "red")
    if assign(ids, counts).status != "covered":
        return set(), False
    pool = set(case.frequency) & counts.keys()
    fitting = {h for h in pool if assign((*ids, h), counts).status == "covered"}
    return fitting, 3 <= len(fitting) < len(pool)


def selections(db, split, run):
    if not run:
        return {}
    tasks, _ = experiments(db, split)
    _, replies = asyncio.run(collect(tasks, journal_path(run)))
    return {t.case.game.id: replies[key(t)].ids[0] for t in tasks
            if t.label == "original" and replies[key(t)].status == "ok"}


def audit_case(db, case, windows, subsets, choice=None):
    answers = {name: solutions(case, counts) for name, counts in windows.items()}
    full, original = answers["3"]
    # 三日口径必须与重新计算本手的模型可见证据一致。
    reference = finishers(case.context)
    if full != (reference or set()):
        raise ValueError("原题可行集无法复现")
    leave_out = [solutions(case, counts) for counts in subsets]
    common = full.intersection(*(fitting for fitting, _ in leave_out))
    answers["all_omissions"] = common, len(common) >= 3 and all(ok for _, ok in leave_out)
    labels = diagnostic_labels(db, case.game.id)
    output = {}
    for name, (fitting, eligible) in answers.items():
        if not fitting <= full:
            raise ValueError("缩短参考期不应新增分路证据")
        counts = windows.get(name)
        stats = {
            "eligible": int(eligible), "retained": len(fitting) / len(full) if original else None,
            "any_possible": int(bool(fitting)) if original else None,
            "choice_supported": int(choice in fitting) if choice in full else None,
            "choice_if_possible": int(choice in fitting) if choice in full and fitting else None,
        }
        if counts is not None and labels:
            present = sum(h in counts for h in labels)
            correct = sum(lane in counts.get(h, {}) for h, lane in labels.items())
            stats.update({"position_slots": len(labels), "known": present, "supported": correct})
        output[name] = stats
    return {"game": case.game.id, "match": case.game.match, "group": case.game.group,
            "league": case.league, "windows": output}


def summarize(rows, name):
    records = [(row["match"], row["windows"][name]) for row in rows]
    slots, known, supported = (sum(r.get(k, 0) for _, r in records)
                               for k in ("position_slots", "known", "supported"))
    return {
        "games": len(rows), "eligible": sum(r["eligible"] for _, r in records),
        "retained": interval((m, r["retained"]) for m, r in records),
        "any_possible": sum(r["any_possible"] or 0 for _, r in records),
        "choice_supported": interval((m, r["choice_supported"]) for m, r in records),
        "choice_if_possible": interval((m, r["choice_if_possible"]) for m, r in records),
        "slots": slots, "known": known, "supported": supported,
        "slot_coverage": known / slots if slots else None,
        "role_support": supported / slots if slots else None,
    }


def evaluate(db, split, run=None):
    chosen = selections(db, split, run)
    cases = {s.game.id: s for s in scenarios(db, split)}
    rows = []
    for batch in cohorts(db, split):
        windows, subsets = references(db, batch)
        rows.extend(audit_case(db, cases[g.id], windows, subsets, chosen.get(g.id)) for g in batch.target)
    return {"split": split, "run": run, "games": rows,
            "overall": {name: summarize(rows, name) for name in ("3", "2", "1", "all_omissions")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    parser.add_argument("--run", help="可选。已完成的末选批次，仅离线核对原先首选的证据是否仍在")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split, args.run), ensure_ascii=False, indent=2))
