"""模型调用仅在显式启用时发生。模拟错误不得泄漏文本或被重抽。"""

import asyncio
import json
from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment import responses
from assessment.cohorts import connect
from assessment.probes import experiments
from bpmind.coach import CoachError


def test_live_is_explicit_and_does_not_retry_bad_calls(monkeypatch, tmp_path):
    with closing(connect()) as db:
        tasks = experiments(db, "development")[0][:3]
    path = tmp_path / "calls.json"
    calls = []

    async def fake(request, connection):
        assert request.context.bp_reference is None
        calls.append(request)
        if len(calls) == 1:
            raise CoachError(502, "模拟错误，不能记录此字符串")
        return SimpleNamespace(recommendations=[
            SimpleNamespace(hero_id=h.id, reason="不留存理由") for h in request.context.legal_heroes[:3]])

    monkeypatch.setattr(responses.model_store, "current", lambda: SimpleNamespace(
        connection=SimpleNamespace(model="test", api_key="must-not-appear")))
    monkeypatch.setattr(responses.analysis, "analyze", fake)
    with pytest.raises(ValueError, match="离线"):
        asyncio.run(responses.collect(tasks, path))
    assert not calls
    progress, _ = asyncio.run(responses.collect(tasks, path, live=True, jobs=1, limit=1))
    assert progress["status"] == {"invalid": 1}
    final = asyncio.run(responses.collect(tasks, path, live=True))
    assert final[0]["status"] == {"ok": 2, "invalid": 1}
    assert asyncio.run(responses.collect(tasks, path)) == final and len(calls) == 3
    content = path.read_text()
    assert all(raw not in content for raw in ("模拟错误", "不留存理由", "must-not-appear", tasks[0].case.game.id))
    with pytest.raises(ValueError, match="批次"):
        asyncio.run(responses.collect(tasks[:-1], path))
    broken = json.loads(content)
    broken["responses"][responses.key(tasks[1])]["ids"] = ["1"] * 3
    path.write_text(json.dumps(broken))
    with pytest.raises(ValueError, match="候选"):
        asyncio.run(responses.collect(tasks, path))


def test_interrupted_request_keeps_a_failure(monkeypatch, tmp_path):
    with closing(connect()) as db:
        tasks = experiments(db, "development")[0][:1]
    path = tmp_path / "calls.json"

    async def interrupted(*_):
        raise RuntimeError("模拟中断")

    monkeypatch.setattr(responses.model_store, "current",
                        lambda: SimpleNamespace(connection=SimpleNamespace(model="test")))
    monkeypatch.setattr(responses.analysis, "analyze", interrupted)
    with pytest.raises(RuntimeError, match="模拟中断"):
        asyncio.run(responses.collect(tasks, path, live=True))
    result, _ = asyncio.run(responses.collect(tasks, path, live=True))
    assert result["status"] == {"interrupted": 1}
