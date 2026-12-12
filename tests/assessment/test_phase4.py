"""离线报告拒绝不完整批次，并分开有效题、全题和未测。"""

import asyncio
import hashlib
from contextlib import closing

import pytest

from assessment import density, panel, phase4, reserve, responses
from assessment.cohorts import connect
from assessment.objectives import finishers


def offline():
    raise AssertionError("不能读取模型连接")


def save(name, tasks, protocol, valid):
    replies = {}
    for task in tasks:
        key = protocol.digest(task)
        ids = sorted(finishers(task.case.context))[:3] if valid(task) else []
        replies[key] = responses.Reply(status="ok" if ids else "timeout", ids=ids, ms=100)
    fingerprint = hashlib.sha256("".join(sorted(replies)).encode()).hexdigest()
    responses._write(responses.journal_path(name), "synthetic", fingerprint, replies)


def test_offline_public_card_monitors_every_slot_without_model_results(monkeypatch):
    monkeypatch.setattr(responses.model_store, "current", offline)
    with closing(connect()) as db:
        card = phase4.scorecard(db, "finals", {})
        with pytest.raises(ValueError, match="仅接收"):
            phase4.scorecard(db, "replication", {"panel": "unsupported"})
    assert "0/700" in card and "345/350" in card
    assert "全部位置 | 350" in card and "仅可补位池 | 285" in card
    assert "1 | 140/350" in card and "2 | 270/350" in card
    assert "未测模型成绩" in card and "单一窗口无跨窗口区间" in card
    assert "候选的有 13 道" in card and "20/323" in card
    assert "| 蓝方末禁 | 28 | 22/28 | — | — | — | — | — |" in card


def test_unavailable_answers_are_neither_retried_nor_counted_as_valid(tmp_path, monkeypatch):
    monkeypatch.setattr(responses, "OUTPUT", tmp_path)
    monkeypatch.setattr(responses.model_store, "current", offline)
    with closing(connect()) as db:
        items, _ = asyncio.run(panel.plans(db, "finals"))
        save("limits", items, panel.Panel, lambda t: t.label.endswith("long"))
        tasks, _, _ = asyncio.run(density.plans(db, "finals"))
        save("counts", tasks, density.Protocol, lambda t: True)
        previous, _, _ = reserve.plans(db, "finals")
        save("reserve", previous, responses.Workbench, lambda t: False)
        with pytest.raises(ValueError, match="离线"):
            responses.recorded(items, "missing", panel.Panel)
        with pytest.raises(ValueError, match="批次"):
            responses.recorded(items, "counts", panel.Panel)
        card = phase4.scorecard(db, "finals", {"panel": "limits", "density": "counts", "reserve": "reserve"})
    assert "检索 1,200 | 0/30 | 0/30 | 0/27 | — | 50.00%" in card
    assert "检索 2,400 | 30/30 | 30/30 | 27/27" in card
    assert "1,200 下增加检索 | 0 | — | — | — |" in card
    assert "完整统计相对稀疏检索 | 27 | +0.00" in card
    row = next(line for line in card.splitlines() if line.startswith("| 红方第四选"))
    assert "28 | 17/28 | 0/27" in row and "/27 | — | — | — |" in row
    assert "synthetic" not in card
