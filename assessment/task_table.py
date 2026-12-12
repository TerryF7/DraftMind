"""基础模拟题的同题对照表，供两种离线报告共用。"""

import asyncio
from dataclasses import dataclass

from . import denial, double, evidence, recommend, reserve
from .continuations import preferred
from .estimates import mean, pct
from .evidence_cases import questions, target
from .evidence_model import EvidenceProtocol
from .objectives import finishers
from .probes import experiments
from .responses import key, recorded

RUNS = {"pick": "模拟末选", "double": "连续双选", "ban": "末禁",
        "reserve": "末选空间", "evidence": "结构化证据"}


@dataclass(frozen=True)
class Offline:
    run: str
    live: bool = False
    limit: int | None = None
    jobs: int = 1


def estimate(stats, field):
    data = stats[field]
    if data["mean"] is None:
        return "—"
    return f'{pct(data["mean"])}（{data["n"]} 局）'


def task_table(db, split, runs, n_games):
    lines = [
        "| 任务 | 可评局数 | 全部可评题 | 全题基线 | 仅有效回答 | 有效题基线 | 对照方法 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]

    def row(name, n, rows, field, conditional, baseline, label, *, ref=None, count=False):
        def value(x):
            return f"{x:.2f}" if count and x is not None else pct(x)

        total, valid, paired = "—", "—", "—"
        if rows:
            sample = [r for r in rows if r[field] is not None]
            if len(sample) != n:
                raise ValueError("模型与基线的可评局数不相同")
            total = value(mean([r[field] for r in sample]))
            matched = [r for r in sample if r.get(conditional) is not None]
            if matched:
                valid = f"{value(mean([r[conditional] for r in matched]))}（{len(matched)} 局）"
                paired = value(mean([r[ref] for r in matched]) if ref else baseline)
        lines.append(f"| {name} | {n}/{n_games} | {total} | {value(baseline)} | {valid} | {paired} | {label} |")

    tasks, _ = experiments(db, split)
    originals = [t for t in tasks if t.label == "original"]
    pick = []
    if runs.get("pick"):
        answers = recorded(tasks, runs["pick"])
        pick = recommend.grade(tasks, answers)
        changes = {t.case.game.id for t in tasks if t.label == "switch" and answers[key(t)].status == "ok"}
        for item in pick:
            if item["valid"] and item["game"] in changes:
                item["joint_valid"] = item["switch_both"]
    popularity = mean([int(preferred(t.case.frequency) in finishers(t.case.context)) for t in originals])
    row("末选首选补齐 ↑", len(originals), pick, "first", "first_if_valid", popularity, "热度", ref="frequency")
    row("原题与换位都补齐 ↑", sum(t.label == "switch" for t in tasks),
        pick, "switch_both", "joint_valid", 0, "固定首选")

    tasks, edges, _ = double.plans(db, split)
    paired = asyncio.run(double.run(Offline(runs["double"]), tasks, edges))["games"] if runs.get("double") else []
    popular = mean([double.comparison(t.case, edges[t.case.game.id])[0] for t in tasks])
    row("双选连续补齐 ↑", len(tasks), paired, "completed", "completed_if_both_valid",
        popular, "热度", ref="frequency")

    tasks, _ = denial.experiments(db, split)
    bans = denial.report(tasks, recorded(tasks, runs["ban"]))["games"] if runs.get("ban") else []
    gap = mean([2 / sum(v > 0 for v in denial.choices(t.case.context).values()) for t in tasks])
    row("末禁移除组合 ↑", len(tasks), bans, "pressure", "pressure_if_valid", gap, "按空位", ref="gap_only")

    tasks, options, _ = reserve.plans(db, split)
    remaining = recorded(tasks, runs["reserve"]) if runs.get("reserve") else None
    selection = reserve.decisions(tasks, options, remaining)
    row("末选保留数 ↑", len(tasks), selection if remaining else [], "held", "held_if_valid",
        mean([r["immediate"] for r in selection]), "当前数量", ref="immediate", count=True)

    tasks, _ = questions(db, split)
    qualified = sum(q.label == "observed" and target(q)[0] is not None for q in tasks)
    citation = []
    if runs.get("evidence"):
        answers = recorded(tasks, runs["evidence"], EvidenceProtocol)
        citation = evidence.grade(tasks, answers)
        failed = {q.game for q in tasks if answers[EvidenceProtocol.digest(q)].status != "ok"}
        for item in citation:
            if item["game"] not in failed:
                item["joint_valid"] = item["complete"]
    row("结构化证据三题全对 ↑", qualified, citation, "complete", "joint_valid", 0, "照抄原题")
    return lines
