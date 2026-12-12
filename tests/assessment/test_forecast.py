"""终局镜像测试。合成返回只用于检验方向、泄漏和失败回退。"""

import asyncio
from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment.cohorts import connect
from assessment.forecast import Forecast, Protocol, forecast, plan, report
from bpmind import analysis


def test_mirrored_questions_and_private_metadata(monkeypatch):
    with closing(connect()) as db:
        tasks = plan(db, "development")
    assert len(tasks) == 258
    for first, other in zip(tasks[::2], tasks[1::2], strict=True):
        assert first.game == other.game and first.baseline == other.baseline
        both = [t.position.history for t in (first, other)]
        assert {(a.kind, a.hero_id, a.side == "blue") for a in both[0]} == {
            (a.kind, a.hero_id, a.side == "red") for a in both[1]}

    async def fake(request, connection):
        assert request.win_estimate and not request.recommendations
        assert tasks[0].game.id not in request.model_dump_json()
        assert len(request.context.history) == 20
        return SimpleNamespace(win_estimate=SimpleNamespace(blue=55, reason="不保存"))

    monkeypatch.setattr(analysis, "analyze", fake)
    item = asyncio.run(Protocol.ask(tasks[0], None))
    assert item.blue == 55 and "不保存" not in item.model_dump_json()
    with pytest.raises(ValueError, match="状态"):
        Protocol.read(tasks[0], {**item.model_dump(), "status": "invalid"})


def test_constant_side_bias_cancels_and_missing_estimate_does_not_count():
    with closing(connect()) as db:
        tasks = plan(db, "development")
        replies = {Protocol.digest(q): Forecast(status="ok", blue=56, ids=[], ms=0) for q in tasks}
        scores = report(db, tasks, replies)["overall"]
        assert scores["squad"]["brier"] == pytest.approx(0.249526, abs=1e-6)
        assert scores["adjusted"]["gain"]["mean"] == 0 and scores["mirror_gap_pp"]["mean"] == 12
    first = next(q for q in tasks[:2] if q.label == "observed")
    replies[Protocol.digest(first)] = Forecast(status="ok", blue=44, ids=[], ms=0)
    row = forecast(tasks[:2], replies)[0]
    assert row["symmetric"] == pytest.approx(0.44) and row["adjusted"] < row["squad"]
    replies[Protocol.digest(first)] = Forecast(status="timeout", ids=[], ms=1)
    row = forecast(tasks[:2], replies)[0]
    assert row["both"] == 0 and row["adjusted"] == row["squad"]
