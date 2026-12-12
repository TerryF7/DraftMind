"""按场等权的配对设置与跨阶段断点恢复。"""

import asyncio
from collections import Counter
from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment import responses, transfer
from assessment.cohorts import connect
from assessment.responses import Reply


def test_every_series_supplies_one_case_per_task_and_both_caps():
    with closing(connect()) as db:
        tasks, edges = transfer.plans(db)
    keys = Counter((t.case.game.match, t.case.context.turn, t.label) for t in tasks)
    assert len(keys) == 32 * 2 * 2 and set(keys.values()) == {1}
    for first, second in zip(tasks[::2], tasks[1::2], strict=True):
        assert first.case is second.case and first.label != second.label
    result = transfer.controls(tasks, edges)
    assert result["double"]["delta"]["score"]["mean"] == 1
    assert 0 < result["ban"]["delta"]["score"]["mean"] < 1


def test_model_change_prevents_a_follow_up_call(monkeypatch, tmp_path):
    with closing(connect()) as db:
        tasks, edges = transfer.plans(db)
    tasks = [t for t in tasks if t.case.context.turn == 18][:2]
    args = SimpleNamespace(run="transfer", live=True, limit=2, jobs=1)
    calls = []
    connection = SimpleNamespace(model="one")

    async def answer(ctx, settings):
        calls.append(settings.limit)
        options = edges[tasks[0].case.game.id]
        return Reply(status="ok", ids=sorted(options, key=lambda h: not options[h])[:3], ms=0)

    monkeypatch.setattr(responses, "OUTPUT", tmp_path)
    monkeypatch.setattr(responses, "answer", answer)
    monkeypatch.setattr(responses.model_store, "current", lambda: SimpleNamespace(connection=connection))
    partial = asyncio.run(transfer.evaluate(args, tasks, edges))
    assert "double" not in partial
    connection.model = "two"
    with pytest.raises(ValueError, match="模型"):
        asyncio.run(transfer.evaluate(args, tasks, edges))
    assert sorted(calls) == [1200, 2400]
