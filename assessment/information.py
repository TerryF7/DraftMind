"""实验 24。只变更末选候选的可见统计，比较相同题目的名单排序。"""

import hashlib
from collections import Counter, defaultdict
from random import Random
from contextlib import closing

from .cohorts import cohorts, connect
from .conditional import reference, statistics
from .estimates import interval
from .objectives import finishers
from .ordering import OrderProtocol, Trial
from .probes import experiments
from .ranking import concordance, comparators, indices, original
from .recommend import arguments, execute

ARMS = ("blind", "frequency", "partners")
PROMPT = (
    "这是王者荣耀 KPL 全局 BP 的模拟末选。只参考本题提供的局面和可选的近期样本统计，"
    "按与同期职业队选用习惯的吻合程度，给出红方最可能采用的三个不同备选，按优先级排列。"
    "candidates 内每个英雄都能补齐五路，且互为备选，候选排列没有优先级含义。"
    "round 为系列赛局号。allies 为红方已选，opponents 为蓝方已选，bans 为已禁英雄。"
    "若提供 appearances 表示近期参考期出场小局数，together 按 allies 顺序给出和每位队友的同队出场小局数。"
    "没有给出的统计未知，不得当作零。统计仅代表历史偏好。仅返回候选中的三个字符串 ID。"
)


def payload(case, counts, arm):
    ctx = case.context
    allies = [h for h in ctx.history if h.side == "red" and h.kind == "pick"]
    viable = finishers(ctx)

    def priority(tag):
        return hashlib.sha256(f"order-1/{case.game.id}/{tag}".encode()).digest()

    candidates = []
    for h in sorted(ctx.legal_heroes, key=lambda x: priority(x.id)):
        if h.id in viable:
            row = {"id": h.id, "name": h.name, "lanes": h.lanes}
            if arm in ("frequency", "partners", "shuffled"):
                row["appearances"] = counts.seen[h.id]
            if arm in ("partners", "shuffled"):
                row["together"] = [counts.together[a.hero_id, h.id] for a in allies]
            candidates.append(row)
    if arm == "shuffled":
        # 整行搬动两类计数，标签、分路、顺序和数值分布全部不动。每一行都来自其他英雄。
        order = list(range(len(candidates)))
        Random(priority("shuffle")).shuffle(order)
        source = candidates.copy()
        for dest, src in zip(order, order[1:] + order[:1], strict=True):
            candidates[dest] = {**source[dest], "appearances": source[src]["appearances"],
                                "together": source[src]["together"]}
    return {
        "round": ctx.game,
        "allies": [{"name": a.hero, "lanes": a.lanes} for a in allies],
        "opponents": [{"name": a.hero, "lanes": a.lanes} for a in ctx.history
                      if a.kind == "pick" and a.side == "blue"],
        "bans": [a.hero for a in ctx.history if a.kind == "ban"], "candidates": candidates,
    }


def plans(db, split):
    """只从原局生成请求。先冻结各组输入，评分时才连接实际被遮位置。"""
    tasks, excluded = experiments(db, split)
    references = {}
    for b in cohorts(db, split):
        counts = statistics(reference(db, b))
        references.update({g.id: counts for g in b.target})
    arms = (*ARMS, "shuffled") if split == "replication" else ARMS
    cases, trials = {}, []
    for task in tasks:
        if task.label != "original":
            continue
        c = task.case
        cases[c.game.id] = c
        for arm in sorted(arms, key=lambda a: hashlib.sha256(f"{a}/{c.game.id}".encode()).digest()):
            trials.append(Trial(c.game, c.league, arm, PROMPT, payload(c, references[c.game.id], arm)))
    return trials, cases, excluded


def controls(tasks):
    """检查各组候选包含相同的 ID 和顺序。"""
    variants = defaultdict(set)
    for t in tasks:
        ids = tuple(c["id"] for c in t.payload["candidates"])
        variants[t.game.id].add(ids)
    return {"games": len(variants), "identical_candidates": sum(len(v) == 1 for v in variants.values())}


def summary(rows):
    fields = (*ARMS, "popularity", "allies", "frequency_gain", "partner_gain",
              "both_gain", "vs_rule", "fallback_gain", "all_valid")
    if rows and any("vs_shuffle" in r for r in rows):
        fields += ("shuffled", "vs_shuffle")
    return {f: interval((r["match"], r.get(f)) for r in rows) for f in fields}


def grade(index, cases, tasks, replies):
    by_game = defaultdict(dict)
    valid = Counter()
    for task in tasks:
        answer = replies[OrderProtocol.digest(task)]
        by_game[task.game.id][task.label] = answer
        valid[task.label] += int(answer.status == "ok")
    arms_expected = (*ARMS, "shuffled") if any(t.label == "shuffled" for t in tasks) else ARMS
    rows = []
    for gid, case in cases.items():
        q, counts = original(index, case)
        if q.reason:
            continue
        arms = by_game[gid]
        if set(arms) != set(arms_expected):
            raise ValueError("对照组不完整")
        scores = {k: concordance(q.board.choices, q.hidden, reply.ids)
                  for k, reply in arms.items() if reply.status == "ok"}
        row = {"game": gid, "match": case.game.match, "league": case.league, "group": case.game.group,
               "all_valid": int(len(scores) == len(arms_expected)),
               "fallback_gain": scores.get("partners", 0.5) - scores.get("blind", 0.5)}
        if "shuffled" in arms:
            row["vs_shuffle"] = scores["partners"] - scores["shuffled"] if row["all_valid"] else None
        if row["all_valid"]:
            rules = comparators(q, counts, 3)
            row.update(**scores, **rules,
                       frequency_gain=scores["frequency"] - scores["blind"],
                       partner_gain=scores["partners"] - scores["frequency"],
                       both_gain=scores["partners"] - scores["blind"],
                       vs_rule=scores["partners"] - rules["allies"])
        rows.append(row)
    return {"valid_by_arm": valid, "scorable": len(rows), "overall": summary(rows),
            **{f"by_{k}": {v: summary([r for r in rows if r[k] == v])
                           for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
            "games": rows}


if __name__ == "__main__":
    args = arguments(__doc__, allow_replication=True)
    with closing(connect()) as db:
        trials, cases, excluded = plans(db, args.split)
        execute(trials, excluded, args, controls,
                lambda items, replies: grade(indices(db, args.split), cases, items, replies),
                protocol=OrderProtocol)
