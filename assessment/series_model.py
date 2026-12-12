"""实验 52。单独检验模型对多种续打情形的使用，真实后续行动和复核权重都不上行。"""

import hashlib
import json
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from statistics import median

from . import audit, information, series_risk
from .agent import Protocol
from .cohorts import cohorts, connect
from .estimates import interval
from .full_draft import Simulation
from .ordering import Trial
from .peer_search import labels
from .probes import experiments
from .recommend import arguments, execute
from .responses import recorded

ARMS = ("current", "matrix", "shuffled")
PROMPT = (
    "王者荣耀职业模拟末选。allies 是本队已选，opponents 是对方已选，bans 是已禁，"
    "candidates 都可补齐五路。appearances 是近期参考出场次数。"
    "请选一名英雄，让他在不同情形下相对同情形最佳者的最大差距最小。"
    "如有 worlds，它是各个假设情形下的模拟出场次数差，各候选相同列对应相同情形，"
    "已经计入本手，请勿重复加分。先求每列最高值，再求每行与各列最高值的差距，"
    "选择最大差距最小的行。相同时优先 appearances 较高者，再按英雄数字 ID 较小者。"
    "没有 worlds 时只用题面信息估计。全是模拟练习，不涉及真实胜负。只给一个候选字符串 ID。"
)


@dataclass(frozen=True)
class Exercise:
    sim: Simulation
    question: series_risk.Opportunity
    forecast: dict
    weights: dict


def build_trials(case, weights, matrix):
    base = information.payload(case, None, "blind")
    # 没有日期、局号、队伍、选手或比赛标识。每列只有假设续打后的参考频数差。
    visible = {k: base[k] for k in ("allies", "opponents", "bans")}
    candidates = base["candidates"]
    ids = [h["id"] for h in candidates]
    if set(ids) != matrix.keys() or len(ids) < 3:
        raise ValueError("推演与模拟末选候选不符")
    # 候选顺序本身已由固定散列打散。错配组循环移动整行，保留数字集合。
    shifted = dict(zip(ids, ids[1:]+ids[:1], strict=True))
    for label in sorted(ARMS, key=lambda k: hashlib.sha256(f"world/1/{case.game.id}/{k}".encode()).digest()):
        rows = []
        for candidate in candidates:
            h = candidate["id"]
            row = {k: candidate[k] for k in ("id", "name", "lanes")}
            row["appearances"] = weights[h]
            if label != "current":
                row["worlds"] = list(matrix[h if label == "matrix" else shifted[h]])
            rows.append(row)
        yield Trial(case.game, case.league, label, PROMPT, {**visible, "candidates": rows}, size=1)


def plans(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    probes, excluded = experiments(db, split)
    wanted = {}
    for p in probes:
        if p.label != "original":
            continue
        c = p.case
        if c.game.number == 5:
            excluded[c.game.id] = "no_later_game"
            continue
        heroes = frozenset(a.hero_id for a in c.context.history if a.side == "red" and a.kind == "pick")
        wanted[c.game.id, 1, heroes] = c
    tasks, cases = [], {}
    for batch in batches:
        sim = Simulation.from_batch(db, batch)
        weights = dict(zip(sim.arena.ids, sim.arena.weights, strict=True))
        for q in series_risk.opportunities(db, batch, sim):
            if q.key not in wanted:
                continue
            c = wanted.pop(q.key)
            paths = series_risk.trajectories(sim, q, "hot")
            if paths is None:
                excluded[c.game.id] = "incomplete_plan"
                continue
            matrix = series_risk.payoffs(paths, c.game.number, weights, q.earliest)
            cases[c.game.id] = Exercise(sim, q, series_risk.regrets(matrix), weights)
            tasks.extend(build_trials(c, weights, matrix))
    if wanted:
        raise ValueError("模拟题无法连接对应推演")
    return tasks, cases, excluded


def controls(tasks, cases):
    visible = defaultdict(set)
    shifted, minimum = 0, 0
    for t in tasks:
        rows = t.payload["candidates"]
        clean = [{k: v for k, v in r.items() if k != "worlds"} for r in rows]
        visible[t.game.id].add(json.dumps({**t.payload, "candidates": clean}, sort_keys=True))
        if t.label == "current":
            continue
        gaps = series_risk.regrets({r["id"]: r["worlds"] for r in rows})
        ex = cases[t.game.id]
        if t.label == "matrix":
            if gaps != ex.forecast:
                raise ValueError("推演收益与出题不一致")
            minimum += min(gaps.values())
        else:
            shifted += int(gaps != ex.forecast)
    if any(len(v) != 1 for v in visible.values()):
        raise ValueError("改变模拟表时更改了其他字段")
    return {"eligible": len(cases), "shifted_gaps": shifted,
            "minimax_gap": minimum / len(cases) if cases else None}


def prescribed(rows):
    """按展示给模型的表计算唯一指令答案，同时执行次数和数字 ID 的破同分规则。"""
    gaps = series_risk.regrets({r["id"]: r["worlds"] for r in rows})
    return min(rows, key=lambda r: (gaps[r["id"]], -r["appearances"], int(r["id"])))["id"]


def grade(db, split, cases, tasks, replies):
    peers = labels(db, cohorts(db, split))
    answers, commands = defaultdict(dict), defaultdict(dict)
    for t in tasks:
        answers[t.game.id][t.label] = replies[Protocol.digest(t)]
        if t.label != "current":
            commands[t.game.id][t.label] = prescribed(t.payload["candidates"])
    output = []
    for gid, ex in cases.items():
        q, sim, gaps = ex.question, ex.sim, ex.forecast
        g = q.board.game
        _, counts, n = peers[g.match]
        check = series_risk.comparison(sim, q, gaps, ex.weights, counts, n)
        if answers[gid].keys() != set(ARMS):
            raise ValueError("缺少同题组")
        row = {"game": gid, "match": g.match, "group": g.group, "evaluated": check is not None}
        picks = {a: reply.ids[0] for a, reply in answers[gid].items() if reply.status == "ok"}
        for label in ARMS:
            reply = answers[gid][label]
            row[label] = {"valid": int(label in picks), "ms": reply.ms,
                          "optimal": int(label in picks and gaps[picks[label]] == min(gaps.values()))}
            if label in commands[gid]:
                expected = commands[gid][label]
                row[label]["followed"] = int(picks.get(label) == expected)
                if label == "shuffled" and gaps[expected] > min(gaps.values()):
                    row[label]["misled"] = row[label]["followed"]
        if len(picks) == len(ARMS):
            picks.update(rule=series_risk.select(gaps, sim.arena.index), hot=min(gaps, key=sim.arena.index.get))
            for label, h in picks.items():
                entry = row.setdefault(label, {})
                entry["planned"] = gaps[h]
                if check:
                    entry["opponent"] = check[1][h]
                    if check[2]:
                        entry["peer"] = check[2][h]
        output.append(row)
    return {"overall": summary(output), "games": output}


def summary(rows):
    result = {"games": len(rows), "arms": {}, "paired": {}}
    for arm in (*ARMS, "rule", "hot"):
        fields = ("planned", "opponent", "peer") + (("valid", "optimal") if arm in ARMS else ())
        if arm in ("matrix", "shuffled"):
            fields += ("followed",)
        if arm == "shuffled":
            fields += ("misled",)
        stats = {k: interval((r["match"], r.get(arm, {}).get(k)) for r in rows) for k in fields}
        if arm in ARMS:
            ms = [r[arm]["ms"] for r in rows if r[arm]["ms"] is not None]
            stats["median_ms"] = median(ms) if ms else None
        result["arms"][arm] = stats
    for base in ("current", "shuffled", "rule", "hot"):
        result["paired"][base] = {
            k: interval((r["match"], r[base][k] - r["matrix"][k]) for r in rows if k in r["matrix"])
            for k in ("planned", "opponent", "peer")}
    return result


def evaluate(db, split, run=None):
    """只读复核。没有批次时只核对题目和预先计算的规则。"""
    tasks, cases, excluded = plans(db, split)
    result = {"split": split, "excluded": len(excluded), "controls": controls(tasks, cases)}
    if run is not None:
        result.update(grade(db, split, cases, tasks, recorded(tasks, run, Protocol)))
    return result


if __name__ == "__main__":
    args = arguments(__doc__, allow_replication=True)
    with closing(connect()) as db:
        tasks, cases, excluded = plans(db, args.split)
        checked = controls(tasks, cases)
        execute(tasks, excluded, args, lambda t: checked,
                lambda t, r: grade(db, args.split, cases, t, r), protocol=Protocol)
