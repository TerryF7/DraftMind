"""实验 51。按多种系列赛长度和开局阵营计算全候选最大后悔值，再替换对手与计数复核。"""

import argparse
import hashlib
import json
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from statistics import fmean

from . import audit
from .cohorts import cohorts, connect, table
from .contrasts import states
from .estimates import interval
from .full_draft import Simulation
from .masking import Board, positions
from .peer_search import labels
from .records import won
from .series import Intervention, continuation, spend


@dataclass(frozen=True)
class Opportunity:
    board: Board
    used: tuple[frozenset, frozenset]
    earliest: int

    @property
    def key(self):
        return self.board.game.id, self.board.camp, frozenset(self.board.allies)


def third_games(db, batch):
    """只在第三局需要判断此前是否 1:1。按战队归属比分，不能按阵营累计。"""
    prior = defaultdict(list)
    result = {}
    for g in batch.target:
        if g.number == 3:
            if len(prior[g.match]) != 2:
                raise ValueError("第三局缺少已完赛的前两局")
            winners = {p.blue if won(db, p.id) else p.red for p in prior[g.match]}
            result[g.id] = 4 if len(winners) == 2 else 3
        elif g.number < 3:
            prior[g.match].append(g)
    return result


def signature(third):
    return hashlib.sha256(json.dumps(third, sort_keys=True).encode()).hexdigest()


def opportunities(db, batch, sim):
    third = third_games(db, batch)
    records = table("replication.csv" if batch.split == "replication" else "calendar.csv")
    record, = (r for r in records if r["membership_sha256"] == batch.fingerprint)
    if signature(third) != record["third_game_sha256"]:
        raise ValueError("第三局开打前的比分条件已变化，请重新核验")
    for g, played, used in states(db, batch):
        if g.number == 5:
            continue
        for board, _, _, _ in positions([(g, played, used)], sim.roles):
            if len(board.choices) > 1:
                team = board.camp
                prior = (spend(used[team], board.allies), spend(used[1-team], board.enemies))
                yield Opportunity(board, prior, third.get(g.id, max(3, g.number)))


def trajectories(sim, question, opponent):
    """每个可补位候选都推到第五局。第三、四局结束的世界只取各自前缀。"""
    b = question.board
    result = {}
    for h in b.choices:
        case = Intervention(b.game, b.camp, question.used, h, h, 0)
        paths = tuple(continuation(sim, case, h, camp, opponent) for camp in (0, 1))
        if None in paths:
            return None
        result[h] = paths
    return result


def payoffs(paths, number, weights, earliest):
    """每个世界的顺序相同。只计首手候选及其后的双方新增选用，九名固定英雄在差值中抵消。"""
    if not 1 <= number <= 4 or not max(3, number) <= earliest <= 5:
        raise ValueError("没有下一局的开局不进入跨局压力测试")
    result = {}
    for h, openings in paths.items():
        scores = []
        for own, opponent in openings:
            if len(own) != 5-number or len(opponent) != 5-number:
                raise ValueError("缺少完整续打路径")
            value = weights[h]
            if number >= earliest:
                scores.append(value)
            for step, (left, right) in enumerate(zip(own, opponent, strict=True), 1):
                value += sum(weights[x] for x in left) - sum(weights[x] for x in right)
                if number + step >= earliest:
                    scores.append(value)
        result[h] = tuple(scores)
    return result


def regrets(matrix):
    """逐列先求同一情形下的可得最高值，每个候选取所有列中最大的落差。"""
    if len(matrix) < 2 or not all(matrix.values()):
        raise ValueError("需要多个候选与至少一个情形")
    best = tuple(map(max, zip(*matrix.values(), strict=True)))
    return {h: max(a-b for a, b in zip(best, values, strict=True)) for h, values in matrix.items()}


def select(gaps, priority):
    return min(gaps, key=lambda h: (gaps[h], priority[h]))


def decision(sim, question, weights):
    paths = trajectories(sim, question, "hot")
    if paths is None:
        return None
    return regrets(payoffs(paths, question.board.game.number, weights, question.earliest))


def comparison(sim, question, forecast, weights, peers, peer_games):
    """先锁定选择，换搭档对手重推。跨场计数只用于最终复核，不传给任何策略。"""
    if forecast is None:
        return None
    g = question.board.game
    a = sim.arena
    hot, chosen = min(forecast, key=a.index.get), select(forecast, a.index)
    paths = trajectories(sim, question, "partners")
    if paths is None:
        return None
    challenge = regrets(payoffs(paths, g.number, weights, question.earliest))
    result = {"changed": int(hot != chosen), "loss_now": weights[hot] - weights[chosen],
              "planned": forecast[hot] - forecast[chosen],
              "hot": challenge[hot], "chosen": challenge[chosen],
              "gain": challenge[hot] - challenge[chosen]}
    validation = {}
    if peer_games:
        weighted = payoffs(paths, g.number, peers, question.earliest)
        validation = {h: v / peer_games for h, v in regrets(weighted).items()}
        result.update(peer_hot=validation[hot], peer_chosen=validation[chosen],
                      peer_gain=validation[hot] - validation[chosen])
    return result, challenge, validation


def summary(rows):
    game_rows = defaultdict(list)
    for r in rows:
        game_rows[r["window"], r["match"], r["game"]].append(r)
    stats = {"slots": len(rows), "games": len(game_rows), "changed": sum(r["changed"] for r in rows)}
    for k in ("loss_now", "planned", "hot", "chosen", "gain", "peer_hot", "peer_chosen", "peer_gain"):
        means = [(w, mid, fmean(r[k] for r in group))
                 for (w, mid, _), group in game_rows.items() if all(k in r for r in group)]
        stats[k] = interval((mid, score) for _, mid, score in means)
        if k in ("gain", "peer_gain"):
            windows = interval((w, score) for w, _, score in means)
            windows["windows"] = windows.pop("series")
            stats[k+"_windows"] = windows
    return stats


def evaluate(db, split, *, pairs=None):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    rows, skipped = [], []
    for b in batches:
        sim = Simulation.from_batch(db, b)
        weights = dict(zip(sim.arena.ids, sim.arena.weights, strict=True))
        frozen = [(q, decision(sim, q, weights)) for q in opportunities(db, b, sim)
                  if pairs is None or q.board.game.match in pairs]
        target = labels(db, [b], pairs=pairs)
        for q, forecast in frozen:
            g = q.board.game
            _, peers, size = target[g.match]
            result = comparison(sim, q, forecast, weights, peers, size)
            if result is None:
                skipped.append({"game": g.id, "camp": q.board.camp, "number": g.number,
                                "when": "planning" if forecast is None else "evaluation"})
                continue
            rows.append({"window": b.key, "game": g.id, "match": g.match, "group": g.group, "number": g.number,
                         "earliest": q.earliest, "choices": len(q.board.choices), **result[0]})
    return {"split": split, "incomplete": len(skipped), "excluded": skipped, "overall": summary(rows),
            "by_group": {k: summary([r for r in rows if r["group"] == k]) for k in sorted({r["group"] for r in rows})},
            "slots": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "replication", "finals"), default="development")
    args = parser.parse_args()
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split), ensure_ascii=False, indent=2))
