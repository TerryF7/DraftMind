"""实验 34。对同一批原题交叉改变工作台短期检索与最大输出上限。"""

import asyncio
import hashlib
import json
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, replace
from statistics import median

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableLambda

from bpmind import analysis, prompts

from .budget import OutputLimit
from .cohorts import cohorts, connect
from .estimates import interval
from .objectives import finishers
from .probes import Task, experiments
from .ranking import concordance, indices, original
from .recommend import arguments, execute
from .responses import Workbench, _recommendations, key
from .retrieval import check, history

LIMITS = {"plain": 1200, "history": 1200, "plain_long": 2400, "history_long": 2400}
PAIRS = {"default_context": ("plain", "history"), "long_context": ("plain_long", "history_long"),
         "plain_limit": ("plain", "plain_long"), "history_limit": ("history", "history_long")}


@dataclass(frozen=True)
class Probe(Task):
    snapshot: str
    supported: bool


def canonical(snapshot):
    return json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def approved(snapshot, ref, sides, context):
    """只接受由冻结战报和选用集合核实的无序搭档关系。"""
    report = snapshot.get("bpEvidence", {})
    keys = {"limitedSeries", "start", "before", "leagueId", "league", "competitionVersion",
            "games", "skipped", "heroes", "rows", "truncated"}
    if ("bpReference" in snapshot or report.keys() != keys or not report["limitedSeries"]
            or any(report[k] != ref[k] for k in ("start", "before", "leagueId"))
            or report["games"] * 2 != len(sides)):
        raise ValueError("检索范围或证据字段变化，不能发送")
    anchors = {x.hero_id for x in context.history if x.kind == "pick" and x.side == context.side}
    viable = finishers(context)
    ids = {h.id for h in context.legal_heroes}
    visible = {a.hero_id: a.hero for a in context.history}
    visible.update({h.id: h.name for h in context.legal_heroes})
    if not report["heroes"].items() <= visible.items():
        raise ValueError("搭档名称与题面不符")
    supported = set()
    for row in report["rows"]:
        if row.keys() != {"kind", "anchorIds", "heroIds", "turns", "hits", "opportunities", "baseHits",
                          "baseOpportunities", "differencePp", "teams", "series", "lastSeen"} or row["kind"] != "partner":
            raise ValueError("只接受已核对的无序搭档行")
        supported.add(check(row, sides, anchors, ids))
    return bool(supported & viable)


async def plans(db, split):
    if split not in ("development", "finals"):
        raise ValueError("仅使用已经确认没有顺序行的末选窗口")
    scope = {}
    for b in cohorts(db, split):
        ref, sides, _ = history(db, b)
        scope.update({g.id: (ref, sides) for g in b.target})
    tasks, excluded = experiments(db, split)
    probes = []
    for t in tasks:
        if t.label != "original":
            continue
        c, ctx = t.case, t.case.context
        if (ctx.turn, ctx.side, ctx.kind) != (20, "red", "pick"):
            raise ValueError("只接受红方模拟末选")
        ref, sides = scope[c.game.id]
        data = ctx.model_dump(by_alias=True)
        data["bpReference"] = {**ref, "decisionDate": c.game.start[:10]}
        scoped = type(ctx).model_validate(data)
        plain = await prompts.model_snapshot(ctx)
        rich = await prompts.model_snapshot(scoped)
        if plain != {k: v for k, v in rich.items() if k != "bpEvidence"}:
            raise ValueError("检索组同时改变了题面")
        supported = approved(rich, ref, sides, ctx)
        for label in sorted(LIMITS, key=lambda k: hashlib.sha256(f"panel/{c.game.id}/{k}".encode()).digest()):
            with_data = label.startswith("history")
            scenario = replace(c, context=scoped) if with_data else c
            probes.append(Probe(label, scenario, canonical(rich if with_data else plain), supported))
    return probes, excluded


ANONYMOUS = "\n这是脱敏模拟题，赛事名与日期未提供。只使用本题的局面与匿名计数。"


COUNTS_GUIDANCE = (
    "\n若 bpEvidence 含 candidateCounts，其中 appearances 为该英雄在同一参考期的出场局数，"
    "together 为按 history 中红方已选顺序与每位队友同队的局数，未提供的统计未知。"
    "它们只反映近期偏好，不作为胜负依据。"
)
Profiles = tuple[tuple[int, tuple[int, ...]], ...]


def public_payload(snapshot, profiles: Profiles | None = None):
    """从零构造发送字段。比赛、战队、选手、日期、自由文本与系列赛白名单一律不转发。"""
    fields = ("side", "kind", "heroId", "hero", "lanes")
    context = {
        "turn": 20, "side": "red", "kind": "pick",
        "history": [{k: a[k] for k in fields} for a in snapshot["history"]],
        "legalHeroes": [{k: h[k] for k in ("id", "name", "lanes")} for h in snapshot["legalHeroes"]],
        "laneGaps": {s: snapshot["laneGaps"][s] for s in ("red", "blue")},
    }
    if "bpEvidence" in snapshot:
        keys = ("kind", "anchorIds", "heroIds", "hits", "opportunities", "baseHits",
                "baseOpportunities", "differencePp")
        context["bpEvidence"] = {"rows": [
            {k: r[k] for k in keys} for r in snapshot["bpEvidence"]["rows"]
        ]}
    if profiles:
        rows = []
        for hero, (seen, pairs) in zip(context["legalHeroes"], profiles, strict=True):
            if (len(pairs) not in (0, 4) or type(seen) is not int or not 0 <= seen <= snapshot["bpEvidence"]["games"]
                    or any(type(n) is not int or n < 0 or n > seen for n in pairs)):
                raise ValueError("候选统计必须是经过核对的非负整数")
            row = {"id": hero["id"], "appearances": seen}
            if pairs:
                row["together"] = list(pairs)
            rows.append(row)
        if len({len(r) for r in rows}) != 1:
            raise ValueError("所有候选的统计列必须相同")
        context["bpEvidence"]["candidateCounts"] = rows
    return {"context": context, "recommendations": True, "winEstimate": False}


@dataclass(frozen=True)
class AnonymousModel:
    model: object
    snapshot: str
    profiles: Profiles | None = None

    def with_structured_output(self, schema, **kwargs):
        if schema is not analysis.ModelAnalysis:
            raise ValueError("工作台输出协议已变化")
        target = self.model.with_structured_output(schema, **kwargs)

        async def send(messages):
            # 检查分析入口最终拼装的局面。连接仅接收重新构造的两条消息。
            original = json.loads(messages[1].content)
            snapshot = original["context"]
            if (canonical(snapshot) != self.snapshot or not original["recommendations"]
                    or original["winEstimate"]):
                raise ValueError("发送前快照变化")
            instructions = analysis.INSTRUCTIONS + ANONYMOUS
            if "bpEvidence" in snapshot:
                instructions += "\n" + prompts.RELATION_GUIDANCE
            if self.profiles is not None:
                instructions += COUNTS_GUIDANCE
            body = json.dumps(public_payload(snapshot, self.profiles), ensure_ascii=False)
            return await target.ainvoke([SystemMessage(content=instructions), HumanMessage(content=body)])

        return RunnableLambda(send)


@dataclass(frozen=True)
class AnonymousLimit(OutputLimit):
    snapshot: str
    profiles: Profiles | None = None

    def chat_model(self, client, *, max_tokens):
        model = super().chat_model(client, max_tokens=max_tokens)
        return AnonymousModel(model, self.snapshot, self.profiles)


class Panel(Workbench):
    @staticmethod
    def digest(task):
        body = [key(task), task.snapshot, LIMITS[task.label],
                public_payload(json.loads(task.snapshot)), ANONYMOUS, "anonymous-panel-v2"]
        return hashlib.sha256(canonical(body).encode()).hexdigest()

    @staticmethod
    async def ask(task, connection):
        return await ask_anonymous(task, connection, LIMITS[task.label])


async def ask_anonymous(task, connection, limit, profiles=None):
    ctx = task.case.context
    if canonical(await prompts.model_snapshot(ctx)) != task.snapshot:
        raise ValueError("实测前检索快照有变，请重新核对")
    request = analysis.AnalysisRequest(context=ctx, recommendations=True, winEstimate=False)
    return await _recommendations(request, AnonymousLimit(connection, limit, task.snapshot, profiles))


def compare(rows, labels):
    before, after = labels
    estimates = {}
    for field in ("valid", "completion", "rank", "fallback", "ms"):
        estimates[field] = interval(
            (r["match"], r[after][field] - r[before][field]) for r in rows
            if r[before][field] is not None and r[after][field] is not None)
    return estimates


def summary(rows, labels=LIMITS, pairs=PAIRS):
    arms = {}
    for label in labels:
        arms[label] = {k: interval((r["match"], r[label][k]) for r in rows)
                       for k in ("valid", "completion", "rank", "fallback", "ms")}
    times = {k: [r[k]["ms"] for r in rows if r[k]["ms"] is not None] for k in labels}
    return {"median_ms": {k: median(t) if t else None for k, t in times.items()},
            "arms": arms, "paired": {k: compare(rows, labels) for k, labels in pairs.items()}}


def grade(index, tasks, replies, *, protocol=Panel, labels=LIMITS, pairs=PAIRS):
    rows = defaultdict(dict)
    for t in tasks:
        c = t.case
        sample, _ = original(index, c)
        reply = replies[protocol.digest(t)]
        row = rows[c.game.id]
        valid = int(reply.status == "ok")
        rank = fallback = None
        if not sample.reason:
            if valid:
                rank = concordance(sample.board.choices, sample.hidden, reply.ids)
            fallback = rank if valid else 0.5
        row.update(game=c.game.id, match=c.game.match, league=c.league, supported=t.supported)
        row[t.label] = {"valid": valid, "completion": int(valid and reply.ids[0] in finishers(c.context)),
                        "rank": rank, "fallback": fallback, "ms": reply.ms}
    data = list(rows.values())
    return {"overall": summary(data, labels, pairs),
            "supported": summary([r for r in data if r["supported"]], labels, pairs),
            "by_league": {k: summary([r for r in data if r["league"] == k], labels, pairs)
                          for k in sorted({r["league"] for r in data})}, "games": data}


def controls(tasks):
    return {"games": len({t.case.game.id for t in tasks}),
            "usable_partner": sum(t.supported and t.label == "history" for t in tasks)}


if __name__ == "__main__":
    args = arguments(__doc__)
    with closing(connect()) as db:
        tasks, excluded = asyncio.run(plans(db, args.split))
        execute(tasks, excluded, args, controls,
                lambda items, replies: grade(indices(db, args.split), items, replies), protocol=Panel)
