"""从发布库复算整份报告。隔离本机模型配置，区分失败、未测和分母变化。"""

import hashlib
from contextlib import closing

import pytest

from assessment import agent, final_report, responses, series_model
from assessment.cohorts import connect


@pytest.fixture
def offline_db(tmp_path, monkeypatch):
    def forbidden():
        raise AssertionError("离线报告不能读取模型配置")

    monkeypatch.setattr(responses.model_store, "current", forbidden)
    monkeypatch.setattr(responses, "OUTPUT", tmp_path)
    with closing(connect()) as db:
        yield db


def test_report_recomputes_with_no_journals_or_external_services(offline_db, tmp_path):
    card = final_report.scorecard(offline_db, "finals", {}, repeats=1)
    assert "8 场 35 局" in card and "0/700" in card and "345/350" in card
    assert "可比较 33/35" in card and "跨位置区分率 97.85%" in card
    assert "30/35 | — | 43.33%" in card and "285/350 | 2.208 | 2.048" in card
    assert "可核对 27/30" in card and "未测模型成绩" in card
    assert "0.0726 | 0.0332 | +0.0394" in card
    assert "210/210" in card and "共 8 场，取 4 对" in card
    assert "70/70 个单方开局" in card and "完成 272/272" in card
    assert "0.1950 | 0.1944 | +0.0006" in card
    assert "0.0479" in card and "不能换算成胜率" in card
    assert "27 局、54 组" in card and "0.7498 | 0.7357" in card
    assert "18.03% 和 8.74%" in card and "未提供禁用概率批次" in card
    assert "None" not in card and not list(tmp_path.iterdir())


def test_rejects_invalid_settings_and_does_not_retry_missing_batches(offline_db):
    for split, runs, options in [
        ("other", {}, {}), ("finals", {"unknown": "test"}, {}), ("finals", {"agent": ""}, {}),
        ("replication", {"reserve": "test"}, {}), ("finals", {}, {"jobs": 0}), ("finals", {}, {"repeats": 0}),
    ]:
        with pytest.raises(ValueError):
            final_report.scorecard(offline_db, split, runs, **options)
    with pytest.raises(ValueError, match="离线"):
        final_report.retrieval(offline_db, "finals", "missing")
    with pytest.raises(ValueError, match="离线"):
        series_model.evaluate(offline_db, "finals", "missing")
    with pytest.raises(ValueError, match="离线"):
        final_report.observed(offline_db, "finals", "missing")


def test_retains_failed_arms_without_counting_them_as_measured_or_exposing_cache(offline_db):
    def failed(run, tasks):
        replies = {agent.Protocol.digest(t): responses.Reply(status="timeout", ids=[], ms=None) for t in tasks}
        plan = hashlib.sha256("".join(sorted(replies)).encode()).hexdigest()
        responses._write(responses.journal_path(run), "synthetic-test", plan, replies)

    items, _ = agent.questions(offline_db, "finals")
    failed("failed-query", [q.trial("lookup") for q in items])
    failed("failed-rank", [q.trial(k) for q in items for k in agent.ARMS if k != "agent"])
    lines = final_report.retrieval(offline_db, "finals", "failed")
    assert "| 主动查三名 | 0/30 | 0 | — | 50.00% | — | — |" in lines
    tasks, _, _ = series_model.plans(offline_db, "finals")
    failed("exercise", tasks)
    lines += final_report.matrix(series_model.evaluate(offline_db, "finals", "exercise"))
    assert "| 正确表 | 0/28 | 0/28 | 0/28 | — | — | — |" in lines
    assert not any("None" in s or "synthetic-test" in s for s in lines)
    with pytest.raises(ValueError, match="批次"):
        series_model.evaluate(offline_db, "finals", "failed-rank")
