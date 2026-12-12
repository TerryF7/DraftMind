"""离线汇总偏好、候选空间、覆盖和同题模型对照，不读取服务连接。"""

import argparse
import asyncio
from contextlib import closing

from . import audit, cold_start, conditional, density, frontier, horizon, information, lengths, open_pool
from . import panel, priorities, ranking, reordering, retrieval, shortlist
from .cohorts import cohorts, connect
from .estimates import pct
from .ordering import OrderProtocol
from .responses import recorded
from .records import roster_coverage

TITLES = {"development": "春夏开发回溯", "replication": "双日参考复查", "finals": "年度总决赛留出"}
RUNS = {"pick": "末选原题", "ban": "末禁", "reserve": "红方第四选", "priorities": "合成末禁",
        "information": "独立排序", "panel": "脱敏检索与上限", "density": "脱敏候选计数"}


def number(value):
    return "—" if value is None else f"{value:.3f}"


def delta(result, *, points=False):
    if result["mean"] is None:
        return "—"
    fmt = (lambda x: f"{100*x:+.2f}") if points else (lambda x: f"{x:+.3f}")
    interval = result["ci95"]
    span = " [" + ", ".join(fmt(x) for x in interval) + "]" if interval else ""
    return fmt(result["mean"]) + span


def fraction(result):
    if not result["n"]:
        return "—"
    return f'{round(result["mean"]*result["n"])}/{result["n"]}'


def preference(db, split, index):
    portion = conditional.evaluate(db, split)["overall"]
    wide = open_pool.evaluate(db, split)
    all_slots = wide["overall"]
    cold = cold_start.evaluate(db, split)["overall"]
    order = ranking.baseline(index)["overall"]
    n = all_slots["slots"]
    lines = [
        "## 终局英雄的职业选择偏好", "",
        "| 口径 | 位置数 | 热度损失 ↓ | 加搭档损失 ↓ | 同局改善 ↑（95% 区间） |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, data, count, a, b, gain in (
        ("仅可补位池", portion, portion["slots"], "popularity", "allies", "gain"),
        ("全部位置", all_slots, n, "lanes", "partners", "pair_gain"),
        ("全部位置 Brier", all_slots, n, "lanes_brier", "partners_brier", "pair_gain_brier"),
    ):
        lines.append(f"| {name} | {count} | {number(data[a]['mean'])} | {number(data[b]['mean'])} | "
                     f"{delta(data[gain])} |")
    lines.extend([
        "", "每个位置遮去一名英雄，只比较同局、同分路依据的两种分布。前两行是对数损失，"
        "不同候选池的绝对值不能横向比较。池外概率为两种分布共有，三行使用同一批比赛。",
        f"参考期未见英雄占 {all_slots['other']}/{n}（{pct(all_slots['other']/n)}），"
        f"预测均值 {pct(all_slots['partners_other']['mean'])}。未见项合并为一类，概率仅用于对照。",
        f"限制为三名备选时，可补位池中热度和搭档的两两排序一致率为 "
        f"{pct(order['popularity']['mean'])} 和 {pct(order['allies']['mean'])}。",
        "", "### 分组和战队依赖", "",
        "| 当轮组别 | 局数 | 实际在可补位池 / 全部位置 | 全位置加搭档的对数损失改善 ↑ |",
        "| --- | ---: | ---: | ---: |",
    ])
    for name, data in wide["by_group"].items():
        lines.append(f"| {name} | {data['games']} | {data['inside']}/{data['slots']} | {delta(data['pair_gain'])} |")
    lines.extend([
        "", f"删去对阵双方全部参考比赛后，池内仍有 {cold['kept']}/{n} 个位置，"
        f"全位置改善为 {delta(cold['cold'])}。"
        f"在可等量删减的 {cold['team_gap']['n']} 局上，保留双方相对删除双方的改善差为 {delta(cold['team_gap'])}。",
        (f"按 {cold['cold_windows']['windows']} 个参考窗口重采样的改善为 {delta(cold['cold_windows'])}。"
         if cold['cold_windows']['ci95'] else "单一窗口无跨窗口区间。"),
    ])
    time = horizon.evaluate(db, split)
    lines.extend([
        "", "### 固定目标局，缩短参考比赛日", "",
        "| 最近比赛日 | 实际在池内 / 全部 | 全位置加搭档改善 ↑ | 固定当前池改用完整计数的改善 ↑ |",
        "| ---: | ---: | ---: | ---: |",
    ])
    for days, result in time["days"].items():
        data = result["overall"]
        extra = delta(data["allies"]) if days != time["full"] else "—"
        lines.append(f"| {days} | {data['inside']}/{n} | {delta(data['gain'])} | {extra} |")
    lines += ["", "最后一列仅比较短窗口有证据且有其他选项的位置。完整窗口不与自身比较。"]
    return lines


def space(db, split, runs):
    lines = [
        "## 模拟禁选的双方选择空间", "",
        "如果能换一手让己方保留更多选择且对手选项不增加，或进一步压缩对方且己方选择不少，首选就未通过。"
        "全题失败记零。仅对同时有模型批次和双方选择空间的题目，计算全题与有效题的同题规则成绩。", "",
        "| 手次 | 能比较双方的局数 | 全部局规则 ↑ | 批次全题通过 ↑ | 批次全题规则 ↑ | 有效题通过 ↑ | 有效题规则 ↑ | 保守重排后 ↑ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for turn, key, label in ((16, "ban", "蓝方末禁"), (17, "reserve", "红方第四选")):
        run = runs.get(key)
        report = frontier.evaluate(db, split, turn, run)
        x = report["overall"]
        overlap = [r["greedy"] for r in report["games"] if "valid" in r]
        matched = f"{sum(overlap)}/{len(overlap)}" if overlap else "—"
        paired = x["on_valid"]
        after = "—"
        if run:
            assess = reordering.evaluate(db, split, turn, run)["overall"]
            if (assess["valid"] != x["valid"] or assess["eligible"] != x["measured"]
                    or assess["on_valid"]["original"] != paired["front"]):
                raise ValueError("名单重排与双方选择空间的题目不一致")
            after = fraction(assess["on_valid"]["stable"])
        lines.append(f"| {label} | {x['games']} | {fraction(x['greedy'])} | {fraction(x['delivered'])} | "
                     f"{matched} | {fraction(paired['front'])} | {fraction(paired['greedy'])} | {after} |")
    lines += ["", "末禁规则优先压缩对方，第四选规则优先保留当前搭档。保守重排只在删去任一参考场后"
              "替代选择仍更优时调整顺序。只比较结构，不含组合价值。"]
    if runs.get("priorities"):
        questions, _ = priorities.questions(db, split)
        replies = recorded([q.task for q in questions], runs["priorities"], OrderProtocol)
        selected = {k: v.ids[0] if v.status == "ok" else None for k, v in replies.items()}
        stats = priorities.grade(questions, selected)["overall"]
        lines.append(f"合成末禁反转题中，四次都有效 {fraction(stats['valid'])}，"
                     f"四次都对 {fraction(stats['complete'])}，限制候选的结果不代表自由推荐。")
    return lines


def evidence(db, split):
    rows = retrieval.evaluate(db, split)
    end = rows["turns"][20]
    stats = end["overall"]
    relevant = sum(r["with_partner"] for r in end["games"] if r["viable"])
    refs = rows["reference"]
    used = sum(r["included"] for r in refs)
    total = sum(r["total"] for r in refs)
    return ["## 末选的短期检索覆盖", "",
            f"实际纳入参考局 {used}/{total}。有搭档记录 {stats['with_partner']}/{stats['games']} 题，"
            f"在 {stats['eligible']} 道有可补位项的题中，{relevant} 道有搭档记录，其中涉及可补位候选的有 {stats['any_usable']} 道。"
            f"题内去重后覆盖 {stats['usable']}/{stats['viable']} 个可补位候选。"
            f"另有 {stats['ordered_rows']} 行依赖未核验的手序。"]


def independent(db, split, run, index):
    trials, cases, _ = information.plans(db, split)
    answers = recorded(trials, run, OrderProtocol)
    result = information.grade(index, cases, trials, answers)
    x = result["overall"]
    lines = [
        "## 独立排序题", "",
        f"可核对 {result['scorable']}/{len(cases)} 题，各组均有效 {fraction(x['all_valid'])}。"
        "只在共同有效题比较，均为三名备选，候选均能补位。",
        "", "| 无统计 ↑ | 出场次数 ↑ | 加搭档 ↑ | 同题规则 ↑ | 完整相对无统计 ↑（百分点） | 相对规则 ↑（百分点） |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {pct(x['blind']['mean'])} | {pct(x['frequency']['mean'])} | {pct(x['partners']['mean'])} | "
        f"{pct(x['allies']['mean'])} | {delta(x['both_gain'], points=True)} | {delta(x['vs_rule'], points=True)} |",
    ]
    if "vs_shuffle" in x:
        lines += ["", f"错配行的一致率为 {pct(x['shuffled']['mean'])}，"
                  f"真实统计相对错配的改善为 {delta(x['vs_shuffle'], points=True)} 个百分点。"]
    return lines


def service_rows(data, labels, deltas, paired):
    stats = data["overall"]
    lines = [
        "| 题面 | 有效交付 ↑ | 首选补齐 ↑ | 有效且可排序 | 有效题一致率 ↑ | 失败按平手 ↑ | 中位耗时 ↓ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for k, name in labels.items():
        a = stats["arms"][k]
        ms = stats["median_ms"][k]
        duration = f"{ms/1000:.2f} 秒" if ms is not None else "—"
        lines.append(f"| {name} | {fraction(a['valid'])} | {fraction(a['completion'])} | "
                     f"{a['rank']['n']}/{a['fallback']['n']} | {pct(a['rank']['mean'])} | "
                     f"{pct(a['fallback']['mean'])} | {duration} |")
    lines += ["", "只在两组都交付且能核对的题上比较排序。等长时逐题截到两份名单中较短的长度。"
              "增量和差额的单位为百分点。", "",
              "| 同题变化 | 可比较 | 原长度增量 ↑ | 等长增量 ↑ | 等长后相对全池规则 ↑ |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for k, name in deltas.items():
        diff = stats["paired"][k]["rank"]
        equal = paired[k]["overall"]
        if diff != equal["native_gain"]:
            raise ValueError("等长对照的原始题目与主报告不一致")
        lines.append(f"| {name} | {diff['n']} | {delta(diff, points=True)} | "
                     f"{delta(equal['equal_gain'], points=True)} | {delta(equal['over_rule'], points=True)} |")
    return lines


def lists(arms, labels):
    result = [
        "| 题面 | 有效题 | 原序 ↑ | 名单内按搭档重排 ↑ | 固定名单上界 ↑ | 同长度全池规则 ↑ |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for k, name in labels.items():
        x = arms[k]
        result.append(f"| {name} | {x['model']['n']} | {pct(x['model']['mean'])} | {pct(x['reranked']['mean'])} | "
                      f"{pct(x['ceiling']['mean'])} | {pct(x['full_rule']['mean'])} |")
    return result


def measured(db, split, runs, index):
    lines, arms, names = [], {}, {}
    if runs.get("pick"):
        s = shortlist.evaluate(db, split, "pick", runs["pick"])["overall"]
        arms["original"] = s["arms"]["original"]
        names["original"] = "工作台原题"
    if runs.get("information"):
        lines.extend(["", *independent(db, split, runs["information"], index)])
    if runs.get("panel"):
        items, _ = asyncio.run(panel.plans(db, split))
        replies = recorded(items, runs["panel"], panel.Panel)
        report = panel.grade(index, items, replies)
        labels = {"plain": "无检索 1,200", "history": "检索 1,200",
                  "plain_long": "无检索 2,400", "history_long": "检索 2,400"}
        effects = {"default_context": "1,200 下增加检索", "long_context": "2,400 下增加检索"}
        paired = lengths.grade(index, items, replies, panel.Panel, panel.PAIRS)
        lines += ["", "## 脱敏工作台检索与输出上限", "", *service_rows(report, labels, effects, paired)]
        gain = report["overall"]["paired"]["history_limit"]["valid"]
        lines.extend(["", f"开启检索时，增加输出上限的交付率增量为 {delta(gain, points=True)}（{gain['n']} 题）。"])
        cases = {t.case.game.id: t.case for t in items if t.label == "plain"}
        answers = shortlist.grouped_replies(items, replies, panel.Panel, panel.LIMITS)
        s = shortlist.grade(index, cases, answers, panel.LIMITS, panel.PAIRS)["overall"]
        for label in ("history", "history_long"):
            arms[label] = s["arms"][label]
            names[label] = labels[label]
    if runs.get("density"):
        items, refs, _ = asyncio.run(density.plans(db, split))
        replies = recorded(items, runs["density"], density.Protocol)
        report = density.grade(index, refs, items, replies)
        labels = {"sparse": "稀疏检索", "frequency": "补齐出场数", "partners": "再加搭档"}
        effects = {"frequency_gain": "补齐出场数", "partner_gain": "在出场数上再加搭档",
                   "both_gain": "完整统计相对稀疏检索"}
        paired = lengths.grade(density.align(index, refs), items, replies, density.Protocol, density.PAIRS)
        lines += ["", "## 脱敏工作台候选计数对照（2,400）", "", *service_rows(report, labels, effects, paired)]
        arms.update(report["shortlist"]["arms"])
        names.update(labels)
    if arms:
        lines += ["", "## 偏好差距能否只靠重排消除", "", *lists(arms, names), "",
                  "上界用到被遮标签，只作事后诊断。其余重排和全池规则均只使用各自的参考证据。"
                  "独立排序要求预测偏好，工作台要求给出建议，不跨任务做差。"]
    if not lines:
        lines += ["", "没有提供本机批次，未测模型成绩。"]
    return lines


def scorecard(db, split, runs):
    if split not in TITLES or set(runs) - RUNS.keys():
        raise ValueError("评估划分或批次类型不受支持")
    if split == "replication" and any(v for k, v in runs.items() if k != "information"):
        raise ValueError("双日复查仅接收独立排序批次")
    audit.integrity(db)
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    games = [g for b in batches for g in b.target]
    players = sum(sum(roster_coverage(db, b)) for b in batches)
    count = audit.coverage(db, games)
    issues = sum(len(audit.pool_issues(db, b.reference)) for b in batches)
    index = ranking.indices(db, split)
    lines = [
        f"# KPL 评估 · {TITLES[split]}", "",
        f"{len(batches)} 个参考窗口，目标共 {count['series']} 场 {count['games']} 局。"
        f"当前选手在参考期有同队记录的出场位为 {players}/{10*len(games)}。"
        f"目标期有精确手序的动作 {count['exact']}/{count['actions']}。"
        f"参考期有 {issues} 局禁用证据存疑，未用于完整候选池校准。", "",
        *preference(db, split, index),
    ]
    if split != "replication":
        lines.extend(["", *space(db, split, runs)])
    lines.extend(["", *evidence(db, split), *measured(db, split, runs, index), "",
                  "只读发布库与指定的本地批次。— 表示未测或没有可比较的样本。除特别说明外，"
                  "方括号为按系列赛重采样的 95% 区间。比赛服版本未知，终局遮盖与模拟前缀不能还原实际手序。"
                  "偏好、结构和交付分开报告，不能换算为胜率。"])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=tuple(TITLES), default="development")
    for k, title in RUNS.items():
        parser.add_argument("--" + k, help=title + "的完整本地批次名")
    args = vars(parser.parse_args())
    split = args.pop("split")
    with closing(connect()) as db:
        print(scorecard(db, split, args))


if __name__ == "__main__":
    main()
