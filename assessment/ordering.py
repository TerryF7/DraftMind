"""针对匿名选项的独立排序测验，仅记录校验过的 ID 列表。"""

import hashlib
import json
import time
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage
from langsmith import tracing_context
from openai import APIError, APIStatusError, APITimeoutError
from pydantic import Field

from bpmind.contracts import HeroId, WireModel

from .cohorts import Game
from .responses import Reply

LIMIT = 2400


@dataclass(frozen=True)
class Trial:
    game: Game
    league: str
    label: str
    instructions: str
    payload: dict
    size: int = 3


class Order(WireModel):
    ids: list[HeroId] = Field(min_length=1, max_length=5)


def legal(task, ids):
    choices = {option["id"] for option in task.payload["candidates"]}
    return len(ids) == len(set(ids)) == task.size and choices.issuperset(ids)


class OrderProtocol:
    @staticmethod
    def digest(task):
        data = [task.game.id, task.label, task.instructions, task.payload, task.size, LIMIT, "order-v1"]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def read(task, data):
        result = Reply.model_validate(data)
        if (result.status == "ok" and not legal(task, result.ids)
                or result.status != "ok" and result.ids):
            raise ValueError("缓存的排序长度、范围或状态有误")
        return result

    @staticmethod
    async def ask(task, connection):
        start = time.perf_counter()
        ids = []
        try:
            with tracing_context(enabled=False):
                async with connection.client() as client:
                    model = connection.chat_model(client, max_tokens=LIMIT)
                    structured = model.with_structured_output(
                        Order, method="json_schema", strict=True, include_raw=True,
                    )
                    response = await structured.ainvoke([
                        SystemMessage(content=task.instructions),
                        HumanMessage(content=json.dumps(task.payload, ensure_ascii=False)),
                    ])
            result = response["parsed"]
            if response["raw"].response_metadata.get("status") != "completed":
                status = "incomplete"
            elif not isinstance(result, Order) or not legal(task, result.ids):
                status = "invalid"
            else:
                ids, status = result.ids, "ok"
        except APITimeoutError:
            status = "timeout"
        except APIStatusError as exc:
            status = f"http_{exc.status_code}"
        except APIError:
            status = "provider"
        except ValueError:
            status = "invalid"
        return Reply(status=status, ids=ids, ms=round(1000 * (time.perf_counter() - start)))
