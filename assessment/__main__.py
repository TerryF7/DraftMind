"""离线汇总 KPL 评估，可附带已有批次重算模型成绩。"""

import argparse
import asyncio
from collections import Counter
from contextlib import closing
from dataclasses import dataclass

from . import audit, contrasts, denial, double, evidence, recommend, reserve, sensitivity
from .cohorts import cohorts, connect
from .continuations import preferred
from .estimates import mean
from .evidence_cases import questions, target
from .evidence_model import EvidenceProtocol
from .objectives import finishers
from .probes import experiments
from .records import roster_coverage
from .responses import Workbench, collect, journal_path, key
from .structure import compatibility


@dataclass(frozen=True)
class Offline:
    run: str
    live: bool = False
    limit: int | None = None
    jobs: int = 1


def pct(value):
    return "—" if value is None else f"{value:.2%}"


def estimate(stats, field):
    data = stats[field]
    if data["mean"] is None:
        return "—"
    return f'{pct(data["mean"])}（{data["n"]} 局）'


def read(tasks, run, protocol=Workbench):
    return asyncio.run(collect(tasks, journal_path(run), protocol=protocol))[1]


def scorecard(db, split, runs):
    audit.integrity(db)
    batches = cohorts(db, split)
    games = [g for b in batches for g in b.target]
    evidence_count = audit.coverage(db, games)
    players = sum(sum(roster_coverage(db, b)) for b in batches)
    tiers = Counter(g.group for g in games)
    structure = contrasts.evaluate(db, compatibility, split)["overall"]
    history = sensitivity.evaluate(db, split, runs.get("pick"))["overall"]
    title = "年度总决赛留出" if split == "finals" else "春夏开发回溯"
    lines = [
        f"# KPL 评估 · {title}", "",
        f"{len(batches)} 个短期窗口，{len({g.match for g in games})} 场 {len(games)} 局。"
        f"当局选手具备同队近期记录的出场位为 {players}/{len(games) * 10}。",
        "、".join(f"{tier} {count} 局" for tier, count in sorted(tiers.items())) + "。",
        f"目标期有精确手序的动作 {evidence_count['exact']}/{evidence_count['actions']}。",
        "", "## 实际阵容结构", "",
        f"可比较 {structure['assessed']}/{len(games)} 局，"
        f"跨位置区分率 {estimate(structure, 'cross')}，同位置平手率 {estimate(structure, 'same_tied')}。",
        "", "## 模拟任务", "",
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
        lines.append(f"| {name} | {n}/{len(games)} | {total} | {value(baseline)} | {valid} | {paired} | {label} |")

    tasks, _ = experiments(db, split)
    originals = [t for t in tasks if t.label == "original"]
    pick = []
    if runs.get("pick"):
        answers = read(tasks, runs["pick"])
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
    bans = denial.report(tasks, read(tasks, runs["ban"]))["games"] if runs.get("ban") else []
    gap = mean([2 / sum(v > 0 for v in denial.choices(t.case.context).values()) for t in tasks])
    row("末禁移除组合 ↑", len(tasks), bans, "pressure", "pressure_if_valid", gap, "按空位", ref="gap_only")

    tasks, options, _ = reserve.plans(db, split)
    remaining = read(tasks, runs["reserve"]) if runs.get("reserve") else None
    selection = reserve.decisions(tasks, options, remaining)
    row("末选保留数 ↑", len(tasks), selection if remaining else [], "held", "held_if_valid",
        mean([r["immediate"] for r in selection]), "当前数量", ref="immediate", count=True)

    tasks, _ = questions(db, split)
    qualified = sum(q.label == "observed" and target(q)[0] is not None for q in tasks)
    citation = []
    if runs.get("evidence"):
        answers = read(tasks, runs["evidence"], EvidenceProtocol)
        citation = evidence.grade(tasks, answers)
        failed = {q.game for q in tasks if answers[EvidenceProtocol.digest(q)].status != "ok"}
        for item in citation:
            if item["game"] not in failed:
                item["joint_valid"] = item["complete"]
    row("结构化证据三题全对 ↑", qualified, citation, "complete", "joint_valid", 0, "照抄原题")

    lines.extend(["", "## 参考期敏感性", "",
                  "| 口径 | 可评末选局数 | 平均保留备选 ↑ | 原首选仍有依据 ↑ |",
                  "| --- | ---: | ---: | ---: |"])
    for k, name in (("3", "三日"), ("2", "最近两日"), ("1", "最近一日"), ("all_omissions", "逐场留一交集")):
        stats = history[k]
        lines.append(f"| {name} | {stats['eligible']} | {pct(stats['retained']['mean'])} | "
                     f"{estimate(stats, 'choice_supported')} |")
    lines.extend(["", "未指定本机批次或指标不适用时显示 —。模拟题的实际手序及比赛服版本未知。"
                  "不同任务分母不同，不能汇总成胜率或战术总分。"])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    for option, title in [("pick", "模拟末选"), ("double", "连续双选"), ("ban", "末禁"),
                          ("reserve", "末选空间"), ("evidence", "结构化证据")]:
        parser.add_argument("--" + option, help=title + "的本地批次名")
    args = vars(parser.parse_args())
    split = args.pop("split")
    with closing(connect()) as db:
        print(scorecard(db, split, args))


if __name__ == "__main__":
    main()
