"""Phase 0–7 汇总。只读发布库和指定的完整回答，不调用模型。"""

import argparse
from contextlib import closing

from . import agent, audit, bottleneck, contrasts, full_draft, list_search, minimax, open_pool, paired_series
from . import ban_probabilities, ban_set, matched_bans
from . import peer_search, phase4, ranking, resources, series, series_model, series_risk, structure, task_table
from .cohorts import cohorts, connect
from .estimates import pct
from .phase4 import TITLES, delta, fraction, number
from .records import roster_coverage

RUNS = {**task_table.RUNS, **phase4.RUNS, "agent": "定额检索与主动查询", "series_model": "跨局收益表",
        "ban_probabilities": "开局禁用概率"}
REPLICATION = {"information", "agent", "series_model", "ban_probabilities"}
TURNS = {16: ("ban", "蓝方末禁"), 17: ("reserve", "红方第四选")}
OPPONENTS = {"hot": "热度", "partners": "搭档"}


def value(stats, field, digits=3):
    x = stats[field]["mean"]
    return "—" if x is None else f"{x:.{digits}f}"


def effect(stats):
    """每局出场频率差额保留四位，单场和单窗不构造区间。"""
    def signed(x):
        return f"{x:+.4f}" if abs(x) >= 0.00005 else "0.0000"
    if not stats["n"]:
        return "—"
    bounds = stats["ci95"]
    return signed(stats["mean"]) + (" [" + ", ".join(map(signed, bounds)) + "]" if bounds else "")


def baseline(db, split, runs):
    release = audit.integrity(db)
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    games = [g for b in batches for g in b.target]
    n = len(games)
    count = audit.coverage(db, games)
    seen = sum(sum(roster_coverage(db, b)) for b in batches)
    issues = sum(len(audit.pool_issues(db, b.reference)) for b in batches)
    base = contrasts.evaluate(db, structure.compatibility, split)["overall"]
    wide = open_pool.evaluate(db, split)
    pool = wide["overall"]
    if base["games"] != n or pool["slots"] != 10*n:
        raise ValueError("阵容或偏好位置分母与赛程不一致")
    lines = [
        f"# KPL 评估 · {TITLES[split]}", "",
        f"发布库 {release['games']:,} 局，{len(batches)} 个窗口，目标 {count['series']} 场 {n} 局。"
        f"目标期精确手序 {count['exact']}/{count['actions']}。"
        "比赛服版本未知。模拟前缀不能当作真实手序，偏好与模拟差额不能换算成胜率。", "",
        "— 代表未提供批次或无适用样本。方括号为按系列赛重抽的 95% 区间，另列场对或窗口时按相应单位重抽。"
        "同一留出期重复分析，未增加独立比赛。", "",
        "## Phase 0–1　时间、分组和当前五人", "",
        f"参考期同队记录覆盖 {seen}/{10*n} 个当局选手出场位。"
        f"有 {issues} 个参考局的禁用证据存疑，已从完整候选池校准中排除。"
        "当前五人用作条件复盘，未将本局分路和胜负作为推荐输入。", "",
        "| 赛事与赛段 | 参考日期 | 参考局 | 目标日期 | 目标局 |",
        "| --- | --- | ---: | --- | ---: |",
    ]
    for b in batches:
        ref, target = b.reference, b.target
        lines.append(f"| {b.league} {b.stage} | {ref[0].start[:10]} 至 {ref[-1].start[:10]} | {len(ref)} | "
                     f"{target[0].start[:10]} 至 {target[-1].start[:10]} | {len(target)} |")
    lines += [
        "", "## Phase 2–3　实力控制与阵容结构", "",
        "战队、分组和双方五人给定时，加入英雄的胜负预测未通过开发筛选，本报告只复算保留的结构与推荐指标。", "",
        f"阵容可比较 {base['assessed']}/{n} 局。跨位置区分率 {task_table.estimate(base, 'cross')}，"
        f"同位置平手率 {task_table.estimate(base, 'same_tied')}。"
        "服务失败留在全题分母。有效题基线只在相同局面计算。", "",
        *task_table.task_table(db, split, runs, n),
        "", "## Phase 4　近期职业选择偏好", "",
        f"真实终局遮去一名英雄，对全部 {pool['slots']} 个位置计分。参考期未见 {pool['other']} 个，合并为一类。"
        f"加入搭档前后，Brier 损失从 {value(pool, 'lanes_brier')} 变为 {value(pool, 'partners_brier')}。", "",
        "| 当轮分组 | 局数 | 实际选择在可补位池 / 全部 | 分路热度损失 ↓ | 加搭档损失 ↓ | 对数损失改善 ↑ |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, x in [("合计", pool), *wide["by_group"].items()]:
        lines.append(f"| {label} | {x['games']} | {x['inside']}/{x['slots']} | {value(x, 'lanes')} | "
                     f"{value(x, 'partners')} | {delta(x['pair_gain'])} |")
    if split != "replication":
        lines += ["", *phase4.space(db, split, runs)]
    lines += ["", *phase4.evidence(db, split)]
    if any(runs.get(key) for key in ("pick", "information", "panel", "density")):
        lines += phase4.measured(db, split, runs, ranking.indices(db, split))
    return lines


def retrieval(db, split, run):
    report = agent.evaluate(db, split, run)
    lines = ["## Phase 5　同一批候选的检索对照", ""]
    if not run:
        rule = report["rule"]
        return lines + [f"可核对 {rule['n']}/{report['eligible']} 题，全池搭档规则两两排序一致率 "
                        f"{pct(rule['mean'])}。未提供主动查询批次，未测模型成绩。"]
    x = report["overall"]
    lines += [
        f"模拟末选可核对 {x['scorable']}/{x['eligible']} 题。只比较被遮英雄与替代者的先后，未列项并列。"
        f"同样列三名的全池搭档规则为 {pct(x['rule']['mean'])}。主动查询包含两次服务耗时。", "",
        "| 统计范围 | 有效交付 ↑ | 可核对且有效 | 有效题一致率 ↑ | 失败按平手 ↑ | 中位耗时 ms ↓ | P95 ms ↓ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    labels = {"blind": "无统计", "frequency": "出场数", "random": "随机查三名", "popular": "热度查三名",
              "agent": "主动查三名", "full": "完整统计"}
    for k, label in labels.items():
        r = x["arms"][k]
        median = r["median_ms"] if r["median_ms"] is not None else "—"
        tail = r["p95_ms"] if r["p95_ms"] is not None else "—"
        lines.append(f"| {label} | {fraction(r['valid'])} | {r['score']['n']} | {pct(r['score']['mean'])} | "
                     f"{pct(r['fallback']['mean'])} | {median} | {tail} |")
    base, active = (x["paired"][k]["score"] for k in ("appearance", "agent_fixed"))
    lines += ["", f"有效同题增加出场数的增量为 {delta(base, points=True)} 个百分点（{base['n']} 题）。"
              f"主动查询对比按热度检索为 {delta(active, points=True)} 个百分点（{active['n']} 题）。"
              f"有效查询中取到同一组三人的有 {fraction(x['lookup']['identical'])}。"]
    return lines


def search(db, split, runs, jobs, repeats):
    lines = ["## Phase 6　末段最坏回复与完整 BP", "",
             "每个首手相对最优保证值的差距越小越好。先用参考出场次数，另在冻结首手后改用同窗其他系列赛的"
             "每局出场频率并重新求回复。两种单位分开比较。", "",
             "| 手次 | 可评局 | 热度差额 ↓ | Rollout 差额 ↓ | UCT 差额 ↓ | 跨场可评局 | 跨场热度差额 ↓ | 跨场精确解差额 ↓ | 跨场改善 ↑ |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    extra = []
    for t, (k, title) in TURNS.items():
        sim = minimax.evaluate(db, split, t)["overall"]
        check = peer_search.assess(db, split, t)
        peer = check["overall"]
        if sim["games"] != check["eligible"] or sim["games"] != peer["hot"]["n"] + check["no_peers"] + check["forced"]:
            raise ValueError("同窗复核与末段推演分母不一致")
        lines.append(f"| {title} | {sim['games']} | {value(sim, 'hot')} | {value(sim, 'rollout')} | "
                     f"{value(sim, 'uct')} | {peer['hot']['n']} | {value(peer, 'hot', 4)} | "
                     f"{value(peer, 'exact', 4)} | {effect(peer['exact_gain'])} |")
        if sim["forced"] or check["no_peers"]:
            extra.append(f"{title} 出现无解边界 {sim['forced']} 局，无其他复核场 {check['no_peers']} 局。")
        if runs.get(k):
            scores = list_search.evaluate(db, split, t, runs[k])
            x = scores["overall"]
            extra.append(f"{title}原题共 {scores['batch']} 局，首选可续打 {fraction(x['viable'])}（限起点可比较）。"
                         f"首选差额 {value(x, 'first')}，其中重排可消除 {value(x, 'rank_gap')}，"
                         f"名单缺失造成 {value(x, 'list_gap')}。同长度热度名单的最小差额 {value(x, 'hot_list')}。")
    if extra:
        lines += ["", *extra, "", "原题未要求优化模拟出场次数。名单内可达到的最小差额只作事后诊断。"]
    whole = full_draft.evaluate(db, split, jobs=jobs, repeats=repeats)
    lines += ["", "### 从第一手重推 20 手", "",
              f"去重后 {whole['unique_starts']} 个开局。每手预算 {whole['budget']}，宽度 {whole['width']}，"
              f"每个开局模拟 {repeats} 个种子，逐一交换阵营。相同开局按目标局出现次数加权。"
              "一局内先平均，变动相对直接热度。", "",
              "| 对手 | 轨迹完成（含基线、换边和重复） ↑ | Rollout 跨场改善 ↑ | UCT 跨场改善 ↑ |",
              "| --- | ---: | ---: | ---: |"]
    for label, name in OPPONENTS.items():
        data = whole["overall"][label]
        completed = sum(data[k]["completed"] for k in full_draft.CHALLENGERS)
        expected = len(full_draft.CHALLENGERS) * data["traces_per_policy"]
        lines.append(f"| {name} | {completed}/{expected} | {effect(data['rollout']['other_series_gain'])} | "
                     f"{effect(data['uct']['other_series_gain'])} |")
    return lines


def observed(db, split, run):
    raw = ban_set.evaluate(db, split)
    x = raw["overall"]
    lines = ["## Phase 7　下一局真实禁用集合", "",
             f"第 2 至 5 局开局前预测双方各自五名禁用英雄，不看当局行动。共 {x['games']} 局、"
             f"{x['sides']} 组。参考池未见 {x['missed']}/{x['sides']*5} 个禁用，均计入 Brier。"
             "加消耗的模型单独估计只有对手能选的英雄的权重。", "",
             "| 分组 | 单方组数 | 阵营频率 Brier ↓ | 加消耗 Brier ↓ | 改善 ↑ | 五名全在池内 | 整组对数损失改善 ↑ |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for title, group in [("合计", x), *raw["by_group"].items()]:
        b, nll = group["brier"], group["log_loss"]["gain"]
        lines.append(f"| {title} | {group['sides']} | {value(b, 'frequency', 4)} | {value(b, 'depletion', 4)} | "
                     f"{effect(b['gain'])} | {nll['n']}/{group['sides']} | {effect(nll)} |")
    check = matched_bans.evaluate(db, split)
    matched = check["overall"]
    lines += ["", f"同日 {matched['pairs']} 对系列赛，固定英雄、局号和阵营。{matched['heroes']} 个英雄对照中，"
              f"仅对手可选和双方可选时的禁用比例为 {pct(matched['exclusive']['mean'])} 和 "
              f"{pct(matched['shared']['mean'])}。两者相差 {delta(matched['gap'], points=True)} 个百分点。"
              f"有 {matched['positive']} 对为正，按场对重抽。双向对照不足的局号与阵营组合有 "
              f"{check['missing_direction']} 个。此处测禁用倾向，不能据此判断禁用的胜负收益。"]
    forecast = ban_probabilities.evaluate(db, split, run)
    m = forecast["overall"]
    if m["sides"] + forecast["excluded"] != x["sides"]:
        raise ValueError("概率对照与整组开局数不一致")
    lines += ["", "### 英雄对的条件禁用概率", "",
              f"开局预先配好 {m['pairs']:,} 对英雄。实际只禁一名 {m['scorable']:,} 对，"
              f"两名都禁 {m['both']:,} 对，都未禁 {m['neither']:,} 对。每个单方局面先平均可评英雄对，"
              f"只在 {m['frequency']['n']}/{m['sides']} 组上计算二元 Brier。"
              f"阵营频率 {value(m, 'frequency', 4)}，加消耗 {value(m, 'depletion', 4)}。"
              "量纲与整组 Brier 不同。"]
    if run:
        lines += ["", "| 提供给模型的信息 | 有效交付 ↑ | 二元 Brier ↓ | 相对只给基础概率改善 ↑ | 相对消耗规则改善 ↑ |",
                  "| --- | ---: | ---: | ---: | ---: |",
                  f"| 仅基础概率 | {fraction(m['prior_valid'])} | {value(m, 'prior', 4)} | — | — |",
                  f"| 再给消耗标记 | {fraction(m['context_valid'])} | {value(m, 'context', 4)} | "
                  f"{effect(m['gain'])} | {effect(m['over_rule'])} |",
                  "", f"失败时回退到基础概率。共同有效的 {m['valid_gain']['n']} 组上，"
                  f"补充消耗标记的改善为 {effect(m['valid_gain'])}。"]
    else:
        lines.append("未提供禁用概率批次，未测模型成绩。")
    return lines


def global_bp(db, split):
    capacity = resources.evaluate(db, split)["overall"]
    floors = bottleneck.evaluate(db, split)["overall"][0]
    games = series.evaluate(db, split)["overall"]
    risk = series_risk.evaluate(db, split)
    x = risk["overall"]
    if x["slots"] + risk["incomplete"] != floors["slots"]:
        raise ValueError("跨局压力测试与静态容量的可替换位置不一致")
    lines = ["## 全局 BP 与后续资源推演", "",
             f"按战队扣除已选，剩余五路可覆盖到第 5 局的有 {fraction(capacity['enough'])} 个单方开局。"
             f"静态下限可提高 {floors['improvable']}/{floors['slots']} 个位置，其中不牺牲当前热度的有 "
             f"{floors['free']} 个。以下只对可以提高下限的位置重新推演双方后续行动。", "",
             "| 对手 | 受影响局 / 位置 | 完成轨迹 ↑ | 保留英雄再选率 ↑ | 己方全段出场次数变化 ↑ | 双方差跨场变化 ↑ |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for k, title in OPPONENTS.items():
        row = games[k]
        if row["slots"] != floors["improvable"]:
            raise ValueError("连续推演与静态保留对照未在同一批位置上进行")
        lines.append(f"| {title} | {row['games']}/{row['slots']} | {row['completed']}/{row['traces']} | "
                     f"{pct(row['reclaimed']['mean'])} | {delta(row['total'])} | {effect(row['other_series'])} |")
    lines += [
        "", "### 允许不同结束局数时的最大后悔值", "",
        f"在比分允许的结束局数和两种开局阵营中，比较同一情形下错过的最大热度差。"
        f"完成 {x['slots']}/{floors['slots']} 个位置，未完成 {risk['incomplete']} 个，"
        f"相对热度改选 {x['changed']} 个。位置先在局内平均，正值表示后悔值下降。", "",
        "| 当轮组别 | 局数 | 位置 | 规划内改善 ↑ | 换对手改善 ↑ | 跨场热度 ↓ | 跨场规划 ↓ | 跨场改善 ↑ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, s in [("合计", x), *risk["by_group"].items()]:
        lines.append(f"| {label} | {s['games']} | {s['slots']} | {value(s, 'planned')} | {delta(s['gain'])} | "
                     f"{value(s, 'peer_hot', 4)} | {value(s, 'peer_chosen', 4)} | {effect(s['peer_gain'])} |")
    return lines


def matrix(report):
    info = report["controls"]
    lines = ["### 模型对跨局收益表的使用", "",
             f"末选有 {info['eligible']} 题能构造对照，排除 {report['excluded']} 题。"
             f"直接解原表的平均最小最大后悔值为 {number(info['minimax_gap'])}。"]
    if "overall" not in report:
        return lines + ["未提供跨局收益表批次，未测模型成绩。"]
    x = report["overall"]
    lines += ["", "| 条件 | 有效交付 ↑ | 原表最优 ↑ | 严格遵从展示表 | 原表后悔值 ↓ | 换对手 ↓ | 再换跨场频率 ↓ |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    labels = {"current": "仅当前信息", "matrix": "正确表", "shuffled": "错配表", "rule": "直接解原表", "hot": "热度"}
    for k, title in labels.items():
        row = x["arms"][k]
        parts = [fraction(row[v]) if v in row else "—" for v in ("valid", "optimal", "followed")]
        lines.append(f"| {title} | {' | '.join(parts)} | {value(row, 'planned')} | "
                     f"{value(row, 'opponent')} | {value(row, 'peer', 4)} |")
    n = x["arms"]["matrix"]
    lines += ["", f"三组模型均有效 {n['planned']['n']}/{x['games']} 题，跨场可比 {n['peer']['n']} 题。"
              f"错配表指向非最优解时，严格照错表选 {fraction(x['arms']['shuffled']['misled'])}。"
              "原表最优允许同分，严格遵从另核对破同分规则。题面要求照表计算，不要求模型自行识别错表。",
              f"跨场后悔值相对仅当前信息下降 {effect(x['paired']['current']['peer'])}，"
              f"相对热度下降 {effect(x['paired']['hot']['peer'])}。"]
    return lines


def independent(db, split):
    report = paired_series.evaluate(db, split)
    sample = report["sample"]
    same = sum(r["group"] == r["review_group"] for r in sample)
    lines = ["## 同一天两场比赛分别出题和复核", "",
             f"共 {report['total']} 场，取 {len(sample)} 对，前场出题 {report['source_games']} 局，"
             f"后场事后复核 {report['review_games']} 局。{same} 对分组标签相同，"
             f"{report['unpaired_days']} 个比赛日无可用配对。每对等权，按对重抽。", "",
             "| 方法 | 可评局 | 改善 / 平手 / 变差的场对 | 相对热度改善 ↑ | 逐一删对后范围 |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for key, name in (("ban", "末禁精确解"), ("pick", "第四选精确解"), ("series", "跨局规划")):
        x = report["metrics"][key]
        ties = x["pairs"] - x["positive"] - x["negative"]
        bounds = x["leave_one_out"]
        span = " 至 ".join(f"{v:+.4f}" for v in bounds) if bounds else "—"
        lines.append(f"| {name} | {x['games']} | {x['positive']} / {ties} / {x['negative']} | "
                     f"{effect(x['effect'])} | {span} |")
    lines += ["", "同窗其他系列赛的计数相互重叠，上表另限一场只担当一种角色。"
              "配对减少了复用，同时缩小了样本。以上均为出场偏好或假设对手下的对照。"]
    return lines


def scorecard(db, split, runs, *, jobs=1, repeats=5):
    if split not in TITLES or set(runs) - RUNS.keys():
        raise ValueError("未知的评估划分或批次类型")
    if not 1 <= jobs <= 8 or repeats < 1:
        raise ValueError("并发数须为 1–8，重复次数须为正")
    active = {k: name for k, name in runs.items() if name is not None}
    if split == "replication" and active.keys() - REPLICATION:
        raise ValueError("双日复查仅接收独立排序、主动查询、开局禁用概率和跨局收益表批次")
    if any(not name for name in active.values()):
        raise ValueError("批次名不能为空")
    lines = baseline(db, split, active)
    lines += ["", *retrieval(db, split, active.get("agent"))]
    exercise = series_model.evaluate(db, split, active.get("series_model"))
    observed_bans = observed(db, split, active.get("ban_probabilities"))
    lines += ["", *search(db, split, active, jobs, repeats),
              "", *observed_bans, "", *global_bp(db, split), "", *matrix(exercise), "", *independent(db, split)]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=tuple(TITLES), default="development")
    parser.add_argument("--jobs", type=int, default=1, help="20 手推演的本地进程数，1–8")
    parser.add_argument("--repeats", type=int, default=5, help="20 手推演的种子数，默认 5")
    for k, title in RUNS.items():
        parser.add_argument("--" + k.replace("_", "-"), help=title + "的完整本地批次名")
    args = vars(parser.parse_args())
    runs = {k: args.pop(k) for k in RUNS}
    with closing(connect()) as db:
        print(scorecard(db, runs=runs, **args))


if __name__ == "__main__":
    main()
