"""实验 02。在相同人员与对手条件下，加入终局选人能否降低胜负预测误差。"""

import argparse
import json
import math
from collections import Counter
from contextlib import closing

from .cohorts import cohorts, connect
from .estimates import interval, mean
from .records import draft, roster_coverage, squads, verify_public, won


def sigmoid(value):
    return 1 / (1 + math.exp(-value))


class Rating:
    """以自然对数几率为单位做在线 Elo 更新。权重事先固定。"""

    def __init__(self):
        self.team, self.group, self.player = Counter(), Counter(), Counter()
        self.bias = 0.0

    def side(self, side):
        players = [self.player[side.team, name] for name in sorted(side.players)]
        return self.team[side.team] + self.group[side.division] + mean(players)

    def logit(self, blue, red):
        return self.bias + self.side(blue) - self.side(red)

    def update(self, blue, red, residual):
        self.bias += 0.025 * residual
        for side, sign in [(blue, 1), (red, -1)]:
            self.team[side.team] += 0.08 * sign * residual
            self.group[side.division] += 0.04 * sign * residual
            for player in side.players:
                self.player[side.team, player] += 0.08 * sign * residual


def predict(db, batch):
    verify_public(db, batch)
    rating = Rating()
    appearances, residuals = Counter(), Counter()
    for game in batch.reference:
        sides = squads(db, game)
        difference = won(db, game.id) - sigmoid(rating.logit(*sides))
        for sign, picks in zip((1, -1), draft(db, game.id).picks, strict=True):
            for hero in picks:
                appearances[hero] += 1
                residuals[hero] += sign * difference
        rating.update(*sides, difference)

    # 对单英雄效应做一次带正则的一阶更新。15 个中性伪样本抑制小样本极端胜率。
    def signal(heroes):
        return sum(4 * residuals[h] / (15 + appearances[h]) for h in heroes)

    rows = []
    for game in batch.target:
        offset = rating.logit(*squads(db, game))
        blue, red = draft(db, game.id).picks
        shift = (signal(blue) - signal(red)) / 5
        rows.append({"match": game.match, "game": game.id, "group": game.group, "league": batch.league,
                     "flat": 0.5, "squad": sigmoid(offset), "draft": sigmoid(offset + shift)})
    return rows


def logloss(p, y):
    return -math.log(p if y else 1 - p)


def summarize(rows):
    models = {}
    for key in ("flat", "squad", "draft"):
        models[key] = {
            "brier": mean([(r[key] - r["won"]) ** 2 for r in rows]),
            "logloss": mean([logloss(r[key], r["won"]) for r in rows]),
        }
    for before, after in [("flat", "squad"), ("squad", "draft")]:
        models[after]["gain"] = interval((r["match"], (r[before] - r["won"]) ** 2 - (r[after] - r["won"]) ** 2)
                                         for r in rows)
    return {"games": len(rows), **models}


def experiment(db, split):
    batches = cohorts(db, split)
    rows = [r for batch in batches for r in predict(db, batch)]
    for row in rows:
        row["won"] = won(db, row["game"])
    return {
        "split": split, "overall": summarize(rows),
        "players_seen": dict(Counter(n for batch in batches for n in roster_coverage(db, batch))),
        **{f"by_{field}": {value: summarize([r for r in rows if r[field] == value])
                           for value in sorted({r[field] for r in rows})} for field in ("league", "group")},
        "games": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    with closing(connect()) as db:
        print(json.dumps(experiment(db, parser.parse_args().split), ensure_ascii=False, indent=2))
