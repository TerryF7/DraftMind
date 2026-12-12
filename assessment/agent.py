"""实验 42。在同一模拟末选中比较定额检索、主动查询和完整统计。"""

import asyncio
import hashlib
import json
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from math import ceil
from statistics import median

from langchain_core.messages import HumanMessage, SystemMessage
from langsmith import tracing_context
from openai import APIError, APIStatusError, APITimeoutError
from pydantic import Field

from bpmind.contracts import HeroId, WireModel

from . import audit, information, ranking
from .cohorts import cohorts, connect
from .conditional import Counts, from_games
from .estimates import interval
from .ordering import LIMIT, Order, Trial, legal
from .probes import experiments
from .recommend import arguments
from .responses import Reply, collect, journal_path
from .retrieval import history
from .scenarios import Scenario

ARMS = ("blind", "frequency", "random", "popular", "agent", "full")
PAIRS = {
    "appearance": ("frequency", "blind"), "fixed": ("popular", "frequency"),
    "agent_fixed": ("agent", "popular"), "agent_random": ("agent", "random"),
    "agent_all": ("agent", "full"), "all_fixed": ("full", "popular"),
    "all_blind": ("full", "blind"), "agent_rule": ("agent", "rule"), "all_rule": ("full", "rule"),
}
INTRO = (
    "这是王者荣耀职业比赛模拟题。红方末选，allies 是己方已选，opponents 是对方已选，bans 是禁用。"
    "candidates 中每名英雄都能补齐五路，顺序与优先级无关。appearances 是近期出场局数。"
    "together 是和每名队友同队出场的局数，按 allies 顺序。缺失值未知，不能当作零。"
)
QUERY = INTRO + "你只有一次查询机会。为预测同期职业选用偏好，调用搭档查询工具，指定三名不同候选的字符串 ID。"
RANK = INTRO + (
    "只根据已提供的局面和统计，按同期职业选用偏好由高到低，给出三个不同的候选字符串 ID。"
    "所有候选都可以选，提供搭档记录的范围不代表推荐。"
)


class PartnerLookup(WireModel):
    """从本题的近期记录中查三名候选与四名队友的同队次数。"""

    ids: list[HeroId] = Field(min_length=3, max_length=3)


class Trace(Reply):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


@dataclass(frozen=True)
class Question:
    case: Scenario
    counts: Counts
    visible: dict

    def trial(self, arm, query=()):
        game = self.case.game
        rows = self.visible["candidates"]
        if arm == "agent":
            selected = set(query)
            if len(query) != 3 or len(selected) != 3 or not selected <= {r["id"] for r in rows}:
                raise ValueError("仅能查询三个不同的可补位候选")
        elif arm == "popular":
            selected = {r["id"] for r in sorted(rows, key=lambda r: -r["appearances"])[:3]}
        elif arm == "random":
            # 题面顺序已按局和英雄 ID 的散列打散，再独立抽三名。
            selected = {r["id"] for r in sorted(rows, key=lambda r: _seed(game.id, r["id"]))[:3]}
        elif arm == "full":
            selected = {r["id"] for r in rows}
        elif arm in ("lookup", "blind", "frequency"):
            selected = set()
        else:
            raise ValueError("未知检索条件")
        candidates = []
        for row in rows:
            item = {k: row[k] for k in ("id", "name", "lanes")}
            if arm != "blind":
                item["appearances"] = row["appearances"]
            if row["id"] in selected:
                item["together"] = row["together"]
            candidates.append(item)
        # 从白名单重建，不把队名、日期、局号、实际选择、场次或赛果送给模型。
        body = {k: self.visible[k] for k in ("allies", "opponents", "bans")}
        body["candidates"] = candidates
        return Trial(game, self.case.league, arm, QUERY if arm == "lookup" else RANK, body)


def _seed(gid, label):
    return hashlib.sha256(f"retrieve-1/{gid}/{label}".encode()).digest()


def questions(db, split):
    batches = cohorts(db, split)
    audit.verify_evidence(db, batches)
    references = {}
    for batch in batches:
        _, sides, _ = history(db, batch)
        counts = from_games([sorted(a[3]) + sorted(b[3])
                             for a, b in zip(sides[::2], sides[1::2], strict=True)])
        references.update({g.id: counts for g in batch.target})
    tasks, excluded = experiments(db, split)
    result = []
    for task in tasks:
        if task.label == "original":
            case = task.case
            counts = references[case.game.id]
            visible = information.payload(case, counts, "partners")
            result.append(Question(case, counts, visible))
    return result, excluded


class Protocol:
    @staticmethod
    def digest(task):
        schema = PartnerLookup if task.label == "lookup" else Order
        body = [task.game.id, task.label, task.payload, task.instructions, task.size,
                schema.model_json_schema(), LIMIT, "bounded-lookup-1"]
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def read(task, data):
        reply = Trace.model_validate(data)
        if (reply.status == "ok" and not legal(task, reply.ids)) or (reply.status != "ok" and reply.ids):
            raise ValueError("保存的选择与请求不一致")
        return reply

    @staticmethod
    async def ask(task, connection):
        start = time.perf_counter()
        ids, usage = [], {}
        try:
            with tracing_context(enabled=False):
                async with connection.client() as client:
                    model = connection.chat_model(client, max_tokens=LIMIT)
                    messages = [SystemMessage(content=task.instructions),
                                HumanMessage(content=json.dumps(task.payload, ensure_ascii=False))]
                    if task.label == "lookup":
                        bound = model.bind_tools([PartnerLookup], tool_choice="PartnerLookup",
                                                 parallel_tool_calls=False, strict=True)
                        raw = await bound.ainvoke(messages)
                        calls = raw.tool_calls
                        parsed = None
                        if (len(calls) == 1 and calls[0]["name"] == "PartnerLookup"
                                and calls[0].get("id") and not raw.invalid_tool_calls):
                            parsed = PartnerLookup.model_validate(calls[0]["args"])
                    else:
                        bound = model.with_structured_output(Order, method="json_schema", strict=True,
                                                             include_raw=True)
                        result = await bound.ainvoke(messages)
                        raw, parsed = result["raw"], result["parsed"]
            usage = raw.usage_metadata or {}
            if raw.response_metadata.get("status") != "completed":
                status = "incomplete"
            elif not isinstance(parsed, (Order, PartnerLookup)) or not legal(task, parsed.ids):
                status = "invalid"
            else:
                status, ids = "ok", parsed.ids
        except APITimeoutError:
            status = "timeout"
        except APIStatusError as exc:
            status = f"http_{exc.status_code}"
        except APIError:
            status = "provider"
        except ValueError:
            status = "invalid"
        return Trace(status=status, ids=ids, ms=round(1000 * (time.perf_counter() - start)),
                     input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))


def ranking_tasks(items, lookups):
    for item in items:
        reply = lookups[Protocol.digest(item.trial("lookup"))]
        for label in sorted(ARMS, key=lambda a: _seed(item.case.game.id, a)):
            if label != "agent":
                yield item.trial(label)
            elif reply.status == "ok":
                yield item.trial(label, reply.ids)


async def measure(items, run, *, live=False, jobs=4, limit=None):
    path = journal_path(run + "-query")
    before = len(json.loads(path.read_text())["responses"]) if limit and path.exists() else 0
    settings = dict(protocol=Protocol, live=live, jobs=jobs)
    plan = [q.trial("lookup") for q in items]
    info, lookups = await collect(plan, path, **settings, limit=limit)
    calls = {"query": info}
    budget = None if limit is None else limit - (len(lookups) - before)
    if len(lookups) != len(plan) or budget == 0:
        return calls, None
    tasks = list(ranking_tasks(items, lookups))
    info, replies = await collect(tasks, journal_path(run + "-rank"), **settings,
                                  expected_model=info["model"], limit=budget)
    calls["rank"] = info
    if len(replies) != len(tasks):
        return calls, None
    return calls, (lookups, tasks, replies)


def total(chain, key):
    values = [getattr(r, key, None) for r in chain]
    return sum(values) if None not in values else None


def grade(index, items, lookups, tasks, replies):
    answers = {(t.game.id, t.label): replies[Protocol.digest(t)] for t in tasks}
    rows = []
    for item in items:
        c = item.case
        q, _ = ranking.original(index, c)
        g = c.game
        plan = lookups[Protocol.digest(item.trial("lookup"))]
        row = {"game": g.id, "match": g.match, "group": g.group, "scorable": q.reason is None,
               "rule": ranking.comparators(q, item.counts, 3)["allies"] if not q.reason else None}
        if plan.status == "ok":
            popular = item.trial("popular").payload["candidates"]
            queried = {r["id"] for r in popular if "together" in r}
            row["common"] = len(queried.intersection(plan.ids))
            row["identical"] = int(row["common"] == 3)
        for label in ARMS:
            chain = [plan] if label == "agent" else []
            if not chain or plan.status == "ok":
                chain.append(answers[g.id, label])
            valid = chain[-1].status == "ok"
            score = (ranking.concordance(q.board.choices, q.hidden, chain[-1].ids)
                     if valid and not q.reason else None)
            row[label] = {
                "valid": int(valid), "score": score, "fallback": (score if valid else 0.5) if not q.reason else None,
                "ms": total(chain, "ms"), "input": total(chain, "input_tokens"),
                "output": total(chain, "output_tokens"),
            }
        rows.append(row)
    return {"overall": summary(rows), "games": rows}


def summary(rows):
    result = {"eligible": len(rows), "scorable": sum(r["scorable"] for r in rows),
              "rule": interval((r["match"], r["rule"]) for r in rows), "arms": {}, "paired": {}}
    result["lookup"] = {k: interval((r["match"], r.get(k)) for r in rows) for k in ("common", "identical")}
    for label in ARMS:
        latencies = sorted(r[label]["ms"] for r in rows if r[label]["ms"] is not None)
        result["arms"][label] = {
            **{k: interval((r["match"], r[label][k]) for r in rows)
               for k in ("valid", "score", "fallback", "input", "output")},
            "median_ms": median(latencies) if latencies else None,
            "p95_ms": latencies[ceil(0.95 * len(latencies)) - 1] if latencies else None,
            "timed": len(latencies),
        }
    for pair, (a, b) in PAIRS.items():
        result["paired"][pair] = {}
        for k in ("score", "fallback"):
            differences = []
            for r in rows:
                left = r[a][k]
                right = r["rule"] if b == "rule" else r[b][k]
                if left is not None and right is not None:
                    differences.append((r["match"], left - right))
            result["paired"][pair][k] = interval(differences)
    # 只有工具实际改查其他英雄时才改变排序输入。相同计数下的波动单列。
    for common in (True, False):
        result["lookup"]["same_gain" if common else "changed_gain"] = interval(
            (r["match"], r["agent"]["score"] - r["popular"]["score"]) for r in rows
            if r.get("identical") == common and r["agent"]["score"] is not None
            and r["popular"]["score"] is not None)
    return result


def evaluate(db, split, run=None, **settings):
    items, excluded = questions(db, split)
    report = {"split": split, "eligible": len(items), "excluded": dict(Counter(excluded.values()))}
    if run is None:
        report["candidates"] = sum(len(i.visible["candidates"]) for i in items)
        index = ranking.indices(db, split)
        scores = []
        for item in items:
            q, _ = ranking.original(index, item.case)
            if not q.reason:
                scores.append((q.board.game.match, ranking.comparators(q, item.counts, 3)["allies"]))
        report["rule"] = interval(scores)
        return report
    report["calls"], result = asyncio.run(measure(items, run, **settings))
    if result:
        report.update(grade(ranking.indices(db, split), items, *result))
    return report


if __name__ == "__main__":
    args = arguments(__doc__, allow_replication=True)
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, args.split, args.run, live=args.live, limit=args.limit, jobs=args.jobs),
                         ensure_ascii=False, indent=2))
