"""脱敏调用工作台分析入口。仅落盘局面摘要、英雄 ID、状态和耗时。"""

import asyncio
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from openai import APIStatusError
from pydantic import BaseModel, ConfigDict, Field

from bpmind import analysis, model_store, prompts
from bpmind.coach import CoachError
from bpmind.contracts import HeroId

from .scenarios import valid_list

OUTPUT = Path(__file__).resolve().parents[1] / "data" / "assessment"


class Reply(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    status: str = Field(pattern=r"^(ok|incomplete|timeout|provider|invalid|interrupted|http_[0-9]{3})$")
    ids: list[HeroId] = Field(max_length=5)
    ms: int | None = Field(ge=0)


def key(task):
    payload = [task.label, task.case.game.id, task.case.context.model_dump(by_alias=True),
               analysis.INSTRUCTIONS, prompts.RELATION_GUIDANCE, "analysis-v1"]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def journal_path(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
        raise ValueError("批次名只支持字母、数字、下划线和连字符")
    return OUTPUT / f"responses-{name}.json"


async def answer(context, connection):
    if context.bp_reference is not None:
        raise ValueError("模拟题不允许调用额外历史数据")
    request = analysis.AnalysisRequest(context=context, recommendations=True, winEstimate=False)
    return await _recommendations(request, connection)


async def _recommendations(request, connection):
    start = time.perf_counter()
    try:
        output = await analysis.analyze(request, connection)
        ids = [r.hero_id for r in output.recommendations]
        status = "ok"
    except CoachError as exc:
        # 不记录异常正文、服务地址、请求内容或自由文本。
        ids = []
        if isinstance(exc.__cause__, APIStatusError):
            status = f"http_{exc.__cause__.status_code}"
        elif exc.status == 504:
            status = "timeout"
        elif "未完成" in str(exc):
            status = "incomplete"
        elif "调用" in str(exc) or "分析失败" in str(exc):
            status = "provider"
        else:
            status = "invalid"
    return Reply(status=status, ids=ids, ms=round(1000 * (time.perf_counter() - start)))


def _write(path, model, fingerprint, replies):
    data = {"model": model, "plan": fingerprint, "responses": {k: r.model_dump() for k, r in replies.items()}}
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        json.dump(data, out, ensure_ascii=False)
    Path(out.name).replace(path)


class Workbench:
    digest = staticmethod(key)

    @staticmethod
    def read(task, data):
        reply = Reply.model_validate(data)
        if (reply.status == "ok" and not valid_list(reply.ids, task.case.frequency)
                or reply.status != "ok" and reply.ids):
            raise ValueError("缓存中的回答与候选或状态不符")
        return reply

    @staticmethod
    async def ask(task, connection):
        return await answer(task.case.context, connection)


async def collect(tasks, path, *, live=False, limit=None, jobs=4, configure=None, protocol=Workbench,
                  expected_model=None):
    """同一批次只补缺失请求，已记录的失败不能重抽。离线复算要求完整批次。"""
    if not 1 <= jobs <= 8 or (limit is not None and limit < 1):
        raise ValueError("并发数必须在 1–8 之间，请求数必须为正")
    plan = {protocol.digest(task): task for task in tasks}
    if not plan or len(plan) != len(tasks):
        raise ValueError("题目为空或重复")
    fingerprint = hashlib.sha256("".join(sorted(plan)).encode()).hexdigest()
    replies = {}
    model = None
    if path.exists():
        cache = json.loads(path.read_text(encoding="utf-8"))
        if cache["plan"] != fingerprint or not plan.keys() >= cache["responses"].keys():
            raise ValueError("批次局面或提示已改变，请换用新批次")
        model = cache["model"]
        if expected_model is not None and model != expected_model:
            raise ValueError("两阶段记录的模型不同")
        for k, data in cache["responses"].items():
            replies[k] = protocol.read(plan[k], data)

    remaining = [k for k in plan if k not in replies]
    if remaining and not live:
        raise ValueError(f"批次缺少 {len(remaining)} 条回答，离线模式不发起调用")
    if remaining:
        connection = model_store.current().connection
        if any(v is not None and connection.model != v for v in (model, expected_model)):
            raise ValueError("本机模型已改变，请换用新批次")
        model = connection.model
        semaphore = asyncio.Semaphore(jobs)

        async def request(k):
            async with semaphore:
                # 发送前占位。程序中断时也保留已尝试请求，避免重抽后掩盖失败。
                replies[k] = Reply(status="interrupted", ids=[], ms=None)
                _write(path, model, fingerprint, replies)
                selected = configure(plan[k], connection) if configure else connection
                reply = await protocol.ask(plan[k], selected)
                replies[k] = reply
                _write(path, model, fingerprint, replies)

        await asyncio.gather(*(request(k) for k in remaining[:limit]))
    metadata = {
        "model": model, "scheduled": len(tasks), "completed": len(replies),
        "status": dict(Counter(r.status for r in replies.values())),
    }
    return metadata, replies


def recorded(tasks, run, protocol=Workbench):
    """只读完整批次，不加载服务配置。"""
    return asyncio.run(collect(tasks, journal_path(run), protocol=protocol))[1]


async def collect_chain(args, tasks, follow, labels, *, configure=None):
    """前一手结果决定第二手输入。两阶段共享本次调用限额和同一模型。"""
    first_label, next_label = labels
    paths = [journal_path(f"{args.run}-{label}") for label in labels]
    before = 0
    if args.live and args.limit and paths[0].exists():
        before = len(json.loads(paths[0].read_text(encoding="utf-8"))["responses"])
    settings = dict(live=args.live, jobs=args.jobs, configure=configure)
    info, first = await collect(tasks, paths[0], limit=args.limit, **settings)
    calls = {first_label: info}
    if len(tasks) != len(first):
        return calls, None
    remaining = list(follow(first))
    if not remaining:
        return calls, (first, {})
    limit = args.limit - (len(first) - before) if args.limit else None
    if limit == 0:
        return calls, None
    finished, second = await collect(remaining, paths[1], limit=limit, expected_model=info["model"], **settings)
    calls[next_label] = finished
    return calls, (first, second) if len(second) == len(remaining) else None
