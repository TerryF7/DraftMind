"""实验 54。只给定开局条件，预测整组五个禁用英雄，不需要当局手序。"""

import argparse
import json
import math
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass

from . import audit
from .cohorts import cohorts, connect
from .contrasts import reviewed, states
from .estimates import interval
from .records import verify_public

ARMS = ("uniform", "frequency", "own", "opposite")


@dataclass(frozen=True)
class Forecast:
    weights: dict
    normalizer: float
    inclusion: dict


def distribution(weights, k=5):
    """每个 k 元集合的概率与元素权重乘积成正比。前后缀多项式只保留 0 至 k 次项。"""
    if not 1 <= k <= len(weights) or not all(math.isfinite(x) and x > 0 for x in weights.values()):
        raise ValueError("候选数或集合权重无效")

    def extend(row, weight):
        return [1.0] + [row[j] + weight * row[j-1] for j in range(1, k+1)]

    items = list(weights.items())
    prefix = [[1.0] + [0.0]*k]
    for _, w in items:
        prefix.append(extend(prefix[-1], w))
    total = prefix[-1][k]
    suffix, probs = prefix[0], {}
    for i in reversed(range(len(items))):
        h, w = items[i]
        other = math.fsum(prefix[i][j]*suffix[k-1-j] for j in range(k))
        probs[h] = w * other / total
        suffix = extend(suffix, w)
    if not math.isclose(math.fsum(probs.values()), k) or max(probs.values()) > 1 + 1e-12:
        raise ValueError("集合包含概率之和或范围不符")
    return Forecast(weights, total, probs)


def loss(forecast, observed):
    if len(observed) != 5 or len(set(observed)) != 5:
        raise ValueError("需要五名不同的禁用英雄")
    probs = forecast.inclusion
    # 未见英雄的预测概率是零，仍为每名未见者计一次完整的平方误差。
    brier = (math.fsum(p*p for p in probs.values()) + 5 - 2*math.fsum(probs.get(h, 0) for h in observed)) / 5
    log_loss = None
    if set(observed) <= probs.keys():
        log_loss = math.log(forecast.normalizer) - math.fsum(math.log(forecast.weights[h]) for h in observed)
    return brier, log_loss


def reference(db, batch):
    verify_public(db, batch)
    rows = [(used, played) for _, played, used, issue in reviewed(db, batch.reference) if not issue]
    heroes = sorted({h for _, p in rows for side in p.bans+p.picks for h in side}, key=int)
    result = []
    for camp in (0, 1):
        selected = Counter(h for _, p in rows for h in p.bans[camp])
        possible = Counter(h for u, _ in rows for h in heroes if h not in u[1-camp])
        result.append({h: (1 + selected[h]) / (1 + possible[h] - selected[h]) for h in heroes})
    return result


def predict(weights, unavailable, own, opposite):
    active = {h: w for h, w in weights.items() if h not in unavailable}
    return {
        "uniform": distribution(dict.fromkeys(active, 1.0)),
        "frequency": distribution(active),
        "own": distribution({h: w * (2 if h in own else 1) for h, w in active.items()}),
        "opposite": distribution({h: w * (2 if h in opposite else 1) for h, w in active.items()}),
    }


def examples(db, batch):
    base = reference(db, batch)
    history = defaultdict(set)
    for g, played, used in states(db, batch):
        if g.number > 1:
            # 只读同场已结束各局，换边时跟随战队。两边预测均固定后才能更新历史。
            for side, team, other in ((0, g.blue, g.red), (1, g.red, g.blue)):
                forecast = predict(base[side], used[1-side], history[g.match, team], history[g.match, other])
                yield g, side, forecast, played.bans[side]
        for team, actions in zip((g.blue, g.red), played.bans, strict=True):
            history[g.match, team].update(actions)


def summary(rows):
    result = {"sides": len(rows), "games": len({r["game"] for r in rows}),
              "missed": sum(r["missed"] for r in rows)}
    for metric in ("brier", "log_loss"):
        data = {}
        for arm in ARMS:
            data[arm] = interval((r["match"], r[arm][metric]) for r in rows)
        for label, control in (("gain", "frequency"), ("over_opposite", "opposite")):
            data[label] = interval((r["match"], r[control][metric] - r["own"][metric]) for r in rows
                                   if r["own"][metric] is not None)
        by_window = interval((r["window"], r["frequency"][metric] - r["own"][metric]) for r in rows
                             if r["own"][metric] is not None)
        by_window["windows"] = by_window.pop("series")
        data["gain_windows"] = by_window
        result[metric] = data
    return result


def evaluate(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    rows = []
    for b in batches:
        for g, camp, forecast, actual in examples(db, b):
            row = {"game": g.id, "match": g.match, "number": g.number, "camp": camp, "window": b.key,
                   "group": g.group, "league": b.league, "missed": len(set(actual)-forecast["frequency"].weights.keys())}
            for name, law in forecast.items():
                score, nll = loss(law, actual)
                row[name] = {"brier": score, "log_loss": nll}
            rows.append(row)
    return {"split": split, "overall": summary(rows),
            **{"by_"+key: {v: summary([r for r in rows if r[key] == v]) for v in sorted({r[key] for r in rows})}
               for key in ("league", "group", "number")}, "sides": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
