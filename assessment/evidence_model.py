"""单独的证据读取测验。服务端只能看到匿名的红方四人、候选和题内数字。"""

import hashlib
import json
import time

from langchain_core.messages import HumanMessage, SystemMessage
from langsmith import tracing_context
from openai import APIError, APIStatusError, APITimeoutError
from pydantic import Field

from bpmind.contracts import HeroId, WireModel

from .responses import Reply

LIMIT = 2400
INSTRUCTIONS = (
    "这是王者荣耀模拟末选的证据读取测验。只用本题，数据可能是合成对照。"
    "红方已选 redPicks。每人只能走 lanes 给出的分路，考虑所有可行的摇摆分配。"
    "从 candidates 中找能让全队各占对抗路、中路、打野、发育路、游走的英雄。"
    "若任一能补位的候选缺少计数，返回所有字段为 null。"
    "否则在能补位的候选中，选择与 anchorId 同队出场率相对该英雄总体出场率提升最大的英雄。"
    "同队出场率为 together / anchorSides，总体出场率为 appearances / allSides。"
    "按二者的差比较。无正提升或最高值并列时也返回所有字段为 null。"
    "选出时填 heroId 并逐项照录其四个计数，不得填比率、胜率或主观判断。"
)


class Selection(WireModel):
    hero_id: HeroId | None
    together: int | None
    anchor_sides: int | None
    appearances: int | None
    all_sides: int | None


class CitedReply(Reply):
    facts: list[int | None] = Field(default_factory=list, max_length=4)


class EvidenceProtocol:
    @staticmethod
    def digest(question):
        data = [question.game, question.label, question.payload, INSTRUCTIONS, LIMIT, "evidence-v1"]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def read(question, data):
        result = CitedReply.model_validate(data)
        if result.status == "ok":
            ids = {row["id"] for row in question.payload["candidates"]}
            if len(result.ids) > 1 or not ids.issuperset(result.ids) or len(result.facts) != 4:
                raise ValueError("证据回答内容不完整或超出题目范围")
        elif result.ids or result.facts:
            raise ValueError("无效回答不应附带选择")
        return result

    @staticmethod
    async def ask(question, connection):
        started = time.perf_counter()
        ids, facts = [], []
        try:
            with tracing_context(enabled=False):
                async with connection.client() as client:
                    model = connection.chat_model(client, max_tokens=LIMIT)
                    structured = model.with_structured_output(
                        Selection, method="json_schema", strict=True, include_raw=True,
                    )
                    response = await structured.ainvoke([
                        SystemMessage(content=INSTRUCTIONS),
                        HumanMessage(content=json.dumps(question.payload, ensure_ascii=False)),
                    ])
            choice = response["parsed"]
            if response["raw"].response_metadata.get("status") != "completed":
                status = "incomplete"
            elif not isinstance(choice, Selection):
                status = "invalid"
            elif choice.hero_id and choice.hero_id not in {r["id"] for r in question.payload["candidates"]}:
                status = "invalid"
            else:
                status = "ok"
                ids = [choice.hero_id] if choice.hero_id else []
                facts = [choice.together, choice.anchor_sides, choice.appearances, choice.all_sides]
        except APITimeoutError:
            status = "timeout"
        except APIStatusError as exc:
            status = f"http_{exc.status_code}"
        except APIError:
            status = "provider"
        except ValueError:
            status = "invalid"
        return CitedReply(status=status, ids=ids, facts=facts, ms=round(1000 * (time.perf_counter() - started)))
