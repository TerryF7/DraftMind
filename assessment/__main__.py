"""离线汇总 KPL 评估，可附带已有批次重算模型成绩。"""

import argparse
from collections import Counter
from contextlib import closing

from . import audit, contrasts, sensitivity
from .cohorts import cohorts, connect
from .estimates import pct
from .records import roster_coverage
from .structure import compatibility
from .task_table import RUNS, estimate, task_table


def scorecard(db, split, runs):
    audit.integrity(db)
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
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
        *task_table(db, split, runs, len(games)),
    ]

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
    for option, title in RUNS.items():
        parser.add_argument("--" + option, help=title + "的本地批次名")
    args = vars(parser.parse_args())
    split = args.pop("split")
    with closing(connect()) as db:
        print(scorecard(db, split, args))


if __name__ == "__main__":
    main()
