"""实验 20。固定双方当局五人，用工作台终局蓝方胜率和镜像复问检验增量。"""

import asyncio
import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass

from pydantic import Field

from bpmind import analysis
from bpmind.coach import Action, CoachError
from data.kpl_dataset.release.bp_history import TURNS

from .cohorts import Game, cohorts, connect
from .contrasts import LANES, lane_reference, states
from .estimates import interval, mean
from .recommend import arguments
from .records import Draft, squads, won
from .responses import Reply, collect, journal_path
from .scenarios import SIDES, simulated


@dataclass(frozen=True)
class Question:
    game: Game
    league: str
    label: str
    position: analysis.FinishedPosition
    baseline: float


class Forecast(Reply):
    blue: int | None = Field(default=None, ge=0, le=100)


class Protocol:
    @staticmethod
    def digest(q):
        data = [q.game.id, q.label, q.position.model_dump(by_alias=True), analysis.INSTRUCTIONS, "outcome-v1"]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def read(q, data):
        result = Forecast.model_validate(data)
        if result.ids or (result.status == "ok") != (result.blue is not None):
            raise ValueError("胜率与请求状态不符")
        return result

    @staticmethod
    async def ask(q, connection):
        request = analysis.AnalysisRequest(context=q.position, recommendations=False, winEstimate=True)
        start = time.perf_counter()
        blue = None
        try:
            output = await analysis.analyze(request, connection)
            blue = output.win_estimate.blue
            status = "ok"
        except CoachError as exc:
            if exc.status == 504:
                status = "timeout"
            elif "未完成" in str(exc):
                status = "incomplete"
            elif "调用" in str(exc) or "分析失败" in str(exc):
                status = "provider"
            else:
                status = "invalid"
        return Forecast(status=status, ids=[], ms=round(1000 * (time.perf_counter() - start)), blue=blue)


def probability(logit):
    return 1 / (1 + math.exp(-logit))


def strength(db, batch):
    # 沿用实验 02 的参数和同队选手身份，只从本窗口参考期更新。
    team, division, player = Counter(), Counter(), Counter()
    blue = 0.0

    def rating(side):
        return team[side.team] + division[side.division] + mean(
            [player[side.team, name] for name in sorted(side.players)])

    def offset(first, second):
        return blue + rating(first) - rating(second)

    for game in batch.reference:
        sides = squads(db, game)
        error = won(db, game.id) - probability(offset(*sides))
        blue += 0.025 * error
        for side, sign in zip(sides, (1, -1), strict=True):
            team[side.team] += 0.08 * sign * error
            division[side.division] += 0.04 * sign * error
            for name in side.players:
                player[side.team, name] += 0.08 * sign * error
    return offset


def plan(db, split):
    tasks = []
    for batch in cohorts(db, split):
        counts, _ = lane_reference(db, batch)
        rating = strength(db, batch)
        for game, played, _ in states(db, batch):
            names = dict(db.execute("SELECT hero_id,hero_name FROM bp_actions WHERE game_id=?", (game.id,)))
            offset = rating(*squads(db, game))
            variants = [("observed", played), ("mirror", Draft(played.picks[::-1], played.bans[::-1]))]
            if hashlib.sha256(game.id.encode()).digest()[0] & 1:
                variants.reverse()
            for label, draft in variants:
                moves = simulated(game.id, draft)
                actions = [Action(
                    side=SIDES[camp - 1], kind=kind, heroId=h, hero=names[h], roles=[],
                    lanes=[lane for lane in LANES if counts.get(h, {}).get(lane)],
                ) for (camp, kind), h in zip(TURNS, moves, strict=True)]
                position = analysis.FinishedPosition(
                    game=game.number, turn=21, bestOf=5, globalBP=True, history=actions, legalHeroes=[],
                    gameVersion="终局集合，手序模拟，分路来自参考期，比赛服版本未知")
                tasks.append(Question(game, batch.league, label, position, offset))
    return tasks


def logit(percent):
    p = max(0.01, min(percent / 100, 0.99))
    return math.log(p / (1 - p))


def forecast(tasks, answers):
    groups = defaultdict(dict)
    for q in tasks:
        groups[q.game.id][q.label] = (q, answers[Protocol.digest(q)].blue)
    rows = []
    for gid, pair in groups.items():
        q, raw = pair["observed"]
        mirror = pair["mirror"][1]
        valid = raw is not None and mirror is not None
        shift = (logit(raw) - logit(mirror)) / 2 if valid else 0
        rows.append({
            "game": gid, "match": q.game.match, "league": q.league, "group": q.game.group,
            "both": int(valid), "raw": raw, "mirror": mirror,
            "mirror_gap_pp": abs(raw + mirror - 100) if valid else None,
            "flat": 0.5, "squad": probability(q.baseline),
            "direct": probability(logit(raw)) if raw is not None else 0.5,
            "symmetric": probability(shift), "adjusted": probability(q.baseline + shift),
        })
    return rows


def scores(rows):
    result = {name: interval((r["match"], r[name]) for r in rows) for name in ("both", "mirror_gap_pp")}
    for name, base in [("flat", "flat"), ("squad", "flat"), ("direct", "flat"),
                       ("symmetric", "flat"), ("adjusted", "squad")]:
        def losses(r, field):
            p = r[field]
            return (p - r["won"]) ** 2, -math.log(p if r["won"] else 1 - p)

        current = [losses(r, name) for r in rows]
        gains = [(r["match"], losses(r, base)[0] - x[0]) for r, x in zip(rows, current, strict=True)]
        result[name] = {"brier": mean([x[0] for x in current]), "logloss": mean([x[1] for x in current]),
                        "gain": interval(gains)}
    return result


def report(db, tasks, answers):
    rows = forecast(tasks, answers)
    for row in rows:
        row["won"] = won(db, row["game"])
    return {"overall": scores(rows), "both": scores([r for r in rows if r["both"]]),
            **{f"by_{k}": {v: scores([r for r in rows if r[k] == v])
                           for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
            "games": rows}


def main():
    args = arguments(__doc__)
    with closing(connect()) as db:
        tasks = plan(db, args.split)
        if not args.run:
            answers = {Protocol.digest(q): Forecast(ids=[], blue=56, status="ok", ms=0) for q in tasks}
            data = {"synthetic": report(db, tasks, answers)["overall"]}
        else:
            calls, answers = asyncio.run(collect(tasks, journal_path(args.run), protocol=Protocol,
                                                 live=args.live, limit=args.limit, jobs=args.jobs))
            data = {"calls": calls}
            if len(answers) == len(tasks):
                data.update(report(db, tasks, answers))
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
