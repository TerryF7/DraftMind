"""实验 16。保守识别工作台推荐理由中能对照已知禁选集合的完整陈述。"""

import hashlib
import re
import time
from contextlib import closing

from pydantic import Field

from bpmind import analysis
from bpmind.coach import CoachError

from .budget import OutputLimit
from .cohorts import connect
from .estimates import interval
from .probes import experiments
from .recommend import arguments, execute
from .responses import Reply, key
from .scenarios import valid_list

SUBJECT = {"已选": "pick", "已拿": "pick", "已选出": "pick", "已锁定": "pick", "已有": "pick",
           "已禁": "ban", "已禁用": "ban", "已ban": "ban"}
DIRECT = re.compile(r"(我方|己方|红方|蓝方|对方|敌方|对面)(" + "|".join(sorted(SUBJECT, key=len, reverse=True)) + r")(.+)")
BANNED = re.compile(r"(.+?)已(?:经)?被(?:禁用|禁掉|ban)")


def check(context, reason):
    """只认无条件、以列举英雄结尾的完整分句，忽略解释、问句和未知别名。"""
    heroes = {a.hero for a in context.history} | {h.name for h in context.legal_heroes}
    known = {(a.side, a.kind, a.hero) for a in context.history}
    banned = {a.hero for a in context.history if a.kind == "ban"}
    other = "blue" if context.side == "red" else "red"
    sides = {"红方": "red", "蓝方": "blue", "我方": context.side, "己方": context.side,
             "对方": other, "敌方": other, "对面": other}
    result = []
    for sentence in re.split(r"[。；;！!]", reason.lower().replace(" ", "")):
        if re.search(r"如果|假设|若|一旦|可能|是否|假如|[？?]", sentence):
            continue
        for part in re.split("[，,]", sentence):
            statement = DIRECT.fullmatch(part)
            ban = BANNED.fullmatch(part)
            if statement:
                subject, action, names = statement.groups()
                items = re.split("[、和与及]", names)
                if set(items) <= heroes:
                    result.extend((sides[subject], SUBJECT[action], h) in known for h in items)
            elif ban and ban[1] in heroes:
                result.append(ban[1] in banned)
    return result


class Facts(Reply):
    checked: int = Field(default=0, ge=0)
    confirmed: int = Field(default=0, ge=0)


class ClaimProtocol:
    @staticmethod
    def digest(task):
        return hashlib.sha256(("claims-v1-2400/" + key(task)).encode()).hexdigest()

    @staticmethod
    def read(task, data):
        result = Facts.model_validate(data)
        if result.status == "ok" and not valid_list(result.ids, task.case.frequency):
            raise ValueError("缓存名单无效")
        if result.confirmed > result.checked or result.status != "ok" and (result.ids or result.checked):
            raise ValueError("陈述计数不一致")
        return result

    @staticmethod
    async def ask(task, connection):
        context = task.case.context
        start = time.perf_counter()
        payload = analysis.AnalysisRequest(context=context, recommendations=True, winEstimate=False)
        try:
            output = await analysis.analyze(payload, OutputLimit(connection, 2400))
        except CoachError:
            return Facts(status="invalid", ids=[], ms=round(1000 * (time.perf_counter() - start)))
        labels = [v for choice in output.recommendations for v in check(context, choice.reason)]
        return Facts(status="ok", ids=[r.hero_id for r in output.recommendations],
                     checked=len(labels), confirmed=sum(labels), ms=round(1000 * (time.perf_counter() - start)))


def report(tasks, replies):
    rows = []
    for t in tasks:
        answer = replies[ClaimProtocol.digest(t)]
        rows.append({
            "match": t.case.game.match, "league": t.case.league, "valid": answer.status == "ok",
            "checked": answer.checked, "confirmed": answer.confirmed,
        })

    def summary(items):
        return {
            "scheduled": len(items), "valid": sum(r["valid"] for r in items),
            "checked": sum(r["checked"] for r in items), "confirmed": sum(r["confirmed"] for r in items),
            "covered": interval((r["match"], int(r["checked"] > 0)) for r in items if r["valid"]),
        }

    return {"total": summary(rows),
            "seasons": {l: summary([r for r in rows if r["league"] == l]) for l in sorted({r["league"] for r in rows})}}


if __name__ == "__main__":
    args = arguments(__doc__)
    if args.split != "development":
        raise SystemExit("本次仅尝试开发样本")
    with closing(connect()) as db:
        tasks, excluded = experiments(db, args.split)
    execute([t for t in tasks if t.label == "original"], excluded, args,
            lambda _: {}, report, protocol=ClaimProtocol)
