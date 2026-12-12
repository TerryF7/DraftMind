"""以系列赛为抽样单位。序列内先聚合，重复、换边和同局的对照不扩大分母。"""

import random
from collections import defaultdict
from statistics import fmean, quantiles


def mean(values):
    return fmean(values) if values else None


def interval(observations, draws=2000):
    """传入 (系列赛 ID, 数值) 元组。配对比较先在同一局面求差。"""
    clusters = defaultdict(list)
    for match, value in observations:
        if value is not None:
            clusters[match].append(value)
    units = [(sum(xs), len(xs)) for _, xs in sorted(clusters.items())]
    result = {"n": sum(n for _, n in units), "series": len(units), "mean": None, "ci95": None}
    if units:
        result["mean"] = sum(total for total, _ in units) / result["n"]
    if len(units) > 1:
        rng = random.Random(20261212)
        values = []
        for _ in range(draws):
            sample = rng.choices(units, k=len(units))
            values.append(sum(x for x, _ in sample) / sum(n for _, n in sample))
        cuts = quantiles(values, n=1000, method="inclusive")
        result["ci95"] = [cuts[24], cuts[974]]
    return result


def pct(value):
    return "—" if value is None else f"{value:.2%}"
