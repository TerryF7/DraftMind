"""按明确给定的历史偏好规则测量选人、数字引用和证据不足时的弃答。"""

from collections import defaultdict
from contextlib import closing

from .cohorts import connect
from .estimates import interval, mean
from .evidence_cases import questions, target
from .evidence_model import CitedReply, EvidenceProtocol
from .recommend import arguments, execute


def check(question, reply):
    hero, facts = target(question)
    ids = [hero] if hero else []
    action = int(reply.status == "ok" and reply.ids == ids)
    exact = int(action and reply.facts == (facts or [None] * 4))
    return {"valid": int(reply.status == "ok"), "decision": action, "exact": exact,
            "choose": action if hero else None, "cited": exact if hero else None,
            "abstain": exact if not hero else None}


def grade(tasks, replies):
    by_game = defaultdict(dict)
    rows = []
    for q in tasks:
        by_game[q.game][q.label] = check(q, replies[EvidenceProtocol.digest(q)])
    for q in tasks:
        if q.label != "observed":
            continue
        group = by_game[q.game]
        base = group["observed"]
        swap = group.get("swap")
        missing = group.get("missing")
        rows.append({
            "league": q.league, "group": q.group, "match": q.match, "game": q.game, **base,
            "changed_both": base["exact"] * swap["exact"] if swap else None,
            "missing_abstain": missing["exact"] if missing else None,
            "complete": base["exact"] * swap["exact"] * missing["exact"] if swap else None,
        })
    return rows


def summarize(rows):
    fields = ("valid", "decision", "exact", "choose", "cited", "abstain",
              "changed_both", "missing_abstain", "complete")
    return {field: interval((r["match"], r[field]) for r in rows) for field in fields}


def report(tasks, replies):
    rows = grade(tasks, replies)
    return {
        "overall": summarize(rows), "games": rows,
        **{f"by_{k}": {v: summarize([r for r in rows if r[k] == v])
                        for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
    }


def controls(tasks):
    output = {}
    for policy in ("abstain", "invent", "copy", "recompute"):
        replies, first = {}, {}
        for q in tasks:
            hero, facts = target(q)
            if policy == "abstain":
                hero, facts = None, None
            if policy == "copy":
                hero, facts = first.setdefault(q.game, (hero, facts))
            if policy == "invent" and facts:
                facts[0] += 1
            replies[EvidenceProtocol.digest(q)] = CitedReply(
                status="ok", ids=[hero] if hero else [], facts=facts or [None] * 4, ms=0,
            )
        rows = grade(tasks, replies)
        output[policy] = {k: mean([r[k] for r in rows if r[k] is not None])
                          for k in ("decision", "cited", "abstain", "changed_both", "missing_abstain", "complete")}
    return output


if __name__ == "__main__":
    args = arguments(__doc__)
    with closing(connect()) as db:
        tasks, excluded = questions(db, args.split)
    execute(tasks, excluded, args, controls, report, protocol=EvidenceProtocol)
