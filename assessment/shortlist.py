"""实验 35。固定推荐集合，分解选入哪些英雄和名单先后的偏好增量。仅离线。"""

import argparse
import asyncio
import json
import math
from collections import defaultdict
from contextlib import closing

from . import information, panel
from .cohorts import connect
from .conditional import distributions
from .estimates import interval
from .ordering import OrderProtocol
from .probes import experiments
from .ranking import concordance, indices, original, truncated
from .responses import Workbench, collect, journal_path

FIELDS = ("model", "random_order", "selection", "ordering", "reranked", "rerank_gain",
          "ceiling", "headroom", "full_rule", "ceiling_over_rule", "model_over_rule", "fit")


def decompose(choices, hidden, ids, scores):
    """名单外并列末位。名单内等概率重排的期望等于原序和倒序的均值。"""
    if not ids or set(choices) != scores.keys():
        raise ValueError("需要非空名单和覆盖可补位池的规则分数")
    model = concordance(choices, hidden, ids)
    chance = (model + concordance(choices, hidden, ids[::-1])) / 2
    listed = [h for h in ids if h in scores]
    if hidden in listed:
        # 同分各赢一半，未入可行池的建议不参与偏好比较，另计有效分路占比。
        losses = sum(0.5 if math.isclose(scores[h], scores[hidden], rel_tol=1e-12)
                     else float(scores[h] > scores[hidden]) for h in listed if h != hidden)
        reranked = 1 - losses / (len(choices) - 1)
        ceiling = 1.0
    else:
        reranked = ceiling = model
    rule = truncated(scores, hidden, len(ids))
    return {"model": model, "random_order": chance, "selection": chance - 0.5,
            "ordering": model - chance, "reranked": reranked, "rerank_gain": reranked - model,
            "ceiling": ceiling, "headroom": ceiling - model, "full_rule": rule,
            "ceiling_over_rule": ceiling - rule, "model_over_rule": model - rule, "fit": len(listed) / len(ids)}


def summary(rows, labels, contrasts):
    def stats(label, field):
        return interval((r["match"], r[label][field]) for r in rows if r[label])

    def delta(before, after, field):
        return interval((r["match"], r[after][field] - r[before][field]) for r in rows
                        if r[before] and r[after])

    return {
        "scorable": len(rows),
        "arms": {k: {f: stats(k, f) for f in FIELDS} for k in labels},
        "paired": {k: {f: delta(a, b, f) for f in ("model", "selection", "ordering", "headroom")}
                   for k, (a, b) in contrasts.items()},
    }


def grade(index, cases, answers, labels, contrasts):
    rows = []
    for gid, case in cases.items():
        q, counts = original(index, case)
        if q.reason:
            continue
        replies = answers[gid]
        if replies.keys() != set(labels):
            raise ValueError("每个局面的比较组必须齐全")
        scores = distributions(q.board, counts)["allies"]
        row = {"game": gid, "match": case.game.match, "league": case.league}
        for label, reply in replies.items():
            row[label] = (decompose(q.board.choices, q.hidden, reply.ids, scores)
                          if reply.status == "ok" else None)
        rows.append(row)
    return {"overall": summary(rows, labels, contrasts),
            "by_league": {k: summary([r for r in rows if r["league"] == k], labels, contrasts)
                          for k in sorted({r["league"] for r in rows})}, "games": rows}


def evaluate(db, split, source, run):
    if source == "information":
        tasks, cases, _ = information.plans(db, split)
        protocol = OrderProtocol
        labels = (*information.ARMS, "shuffled") if split == "replication" else information.ARMS
        contrasts = {"frequency_gain": ("blind", "frequency"), "partner_gain": ("frequency", "partners"),
                     "both_gain": ("blind", "partners")}
        if "shuffled" in labels:
            contrasts["vs_shuffle"] = ("shuffled", "partners")
    elif source == "pick":
        tasks, _ = experiments(db, split)
        protocol = Workbench
        labels = ("original", "reverse")
        cases = {t.case.game.id: t.case for t in tasks if t.label == "original"}
        contrasts = {"reverse_gain": labels}
    elif source == "panel":
        tasks, _ = asyncio.run(panel.plans(db, split))
        protocol = panel.Panel
        labels = tuple(panel.LIMITS)
        cases = {t.case.game.id: t.case for t in tasks if t.label == "plain"}
        contrasts = panel.PAIRS
    else:
        raise ValueError("未知的名单来源")
    meta, replies = asyncio.run(collect(tasks, journal_path(run), protocol=protocol))
    answers = grouped_replies(tasks, replies, protocol, labels)
    return {"source": source, "split": split, "calls": meta,
            **grade(indices(db, split), cases, answers, labels, contrasts)}


def grouped_replies(tasks, replies, protocol, labels):
    answers = defaultdict(dict)
    for t in tasks:
        if t.label not in labels:
            continue
        game = t.game if protocol is OrderProtocol else t.case.game
        if t.label in answers[game.id]:
            raise ValueError("同一位置的回答组重复")
        answers[game.id][t.label] = replies[protocol.digest(t)]
    return answers


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals", "replication"), default="development")
    group = parser.add_mutually_exclusive_group(required=True)
    for name in ("information", "pick", "panel"):
        group.add_argument("--" + name, help="完整本地批次名")
    args = vars(parser.parse_args())
    selected = next(k for k in ("information", "pick", "panel") if args[k])
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args["split"], selected, args[selected]), ensure_ascii=False, indent=2))
