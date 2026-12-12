"""工作台检索面板仅允许已核对的搭档统计，不传系列赛白名单。"""

import asyncio
import json
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from assessment import panel, responses
from assessment.cohorts import cohorts, connect
from assessment.ranking import indices, original
from assessment.retrieval import history


@pytest.fixture(scope="module")
def sample():
    with closing(connect()) as db:
        tasks, _ = asyncio.run(panel.plans(db, "finals"))
        ref, sides, _ = history(db, next(iter(cohorts(db, "finals"))))
        return tasks, ref, sides, indices(db, "finals")


def test_pairs_differ_only_in_evidence_and_output_limit(sample):
    tasks, ref, sides, _ = sample
    assert panel.controls(tasks) == {"games": 30, "usable_partner": 13}
    assert len({panel.Panel.digest(t) for t in tasks}) == len(tasks) == 120
    assert len({t.label for t in tasks[::4]}) > 1
    for i in range(0, len(tasks), 4):
        quartet = {t.label: t for t in tasks[i:i+4]}
        assert quartet.keys() == panel.LIMITS.keys()
        assert quartet["plain"].snapshot == quartet["plain_long"].snapshot
        assert quartet["history"].snapshot == quartet["history_long"].snapshot
        case = quartet["history"]
        rich = json.loads(case.snapshot)
        assert panel.approved(rich, ref, sides, case.case.context) == case.supported
        assert not any(k in case.snapshot for k in ("matchIds", "decisionDate", "bpReference", case.case.game.id))
        rich.pop("bpEvidence")
        assert rich == json.loads(quartet["plain"].snapshot)


def test_rejects_identity_changes_and_unverified_order(sample):
    tasks, ref, sides, _ = sample
    task = next(t for t in tasks if t.label == "history" and t.supported)
    data = json.loads(task.snapshot)
    report = data["bpEvidence"]
    with pytest.raises(ValueError, match="范围"):
        panel.approved({**data, "bpReference": ref}, ref, sides, task.case.context)
    with pytest.raises(ValueError, match="范围"):
        panel.approved({**data, "bpEvidence": {**report, "matchIds": ["42"]}}, ref, sides, task.case.context)
    report["rows"][0]["kind"] = "response"
    with pytest.raises(ValueError, match="无序"):
        panel.approved(data, ref, sides, task.case.context)
    with pytest.raises(ValueError, match="快照"):
        asyncio.run(panel.Panel.ask(replace(task, snapshot="{}"), None))
    with pytest.raises(ValueError, match="历史数据"):
        asyncio.run(responses.answer(task.case.context, None))


def test_measurement_uses_actual_workbench_and_preserves_denominators(sample, monkeypatch):
    tasks, _, _, index = sample
    calls = []

    async def fake(request, connection):
        assert request.recommendations and not request.win_estimate
        calls.append((request.context.bp_reference is not None, connection.limit))
        return SimpleNamespace(recommendations=[
            SimpleNamespace(hero_id=h.id) for h in request.context.legal_heroes[:3]])

    monkeypatch.setattr(responses.analysis, "analyze", fake)
    for task in tasks[:4]:
        assert asyncio.run(panel.Panel.ask(task, object())).status == "ok"
    assert sorted(calls) == [(False, 1200), (False, 2400), (True, 1200), (True, 2400)]
    replies = {}
    for task in tasks:
        q, _ = original(index, task.case)
        pool = sorted(panel.finishers(task.case.context), key=lambda h: h != q.hidden)
        result = (responses.Reply(status="incomplete", ids=[], ms=120) if task.label == "plain"
                  else responses.Reply(status="ok", ids=pool[:3], ms=240))
        replies[panel.Panel.digest(task)] = result
    result = panel.grade(index, tasks, replies)
    overall = result["overall"]
    gain = overall["paired"]["default_context"]
    assert gain["rank"]["n"] == 0 and gain["fallback"]["n"] == 27
    assert gain["fallback"]["mean"] == 0.5
    assert gain["valid"]["n"] == 30 and gain["completion"]["mean"] == 1
    assert gain["ms"]["mean"] == 120 and overall["median_ms"]["plain"] == 120
    assert result["supported"]["arms"]["plain"]["valid"]["n"] == 13


def test_network_boundary_sends_only_new_whitelisted_messages(sample):
    tasks, _, _, _ = sample
    network = []

    class Provider:
        def with_structured_output(self, schema, **kwargs):
            assert schema is panel.analysis.ModelAnalysis
            return self

        async def ainvoke(self, messages):
            network.append(messages)
            return "fake"

    for task in tasks[:4]:
        local = json.loads(task.snapshot)
        local.update(team="private", game=1234, player="private", matchIds=["private"])
        local["history"][0]["comment"] = "private"
        wire = panel.AnonymousModel(Provider(), panel.canonical(local)).with_structured_output(
            panel.analysis.ModelAnalysis)
        msg = [SimpleNamespace(content="private"), SimpleNamespace(content=json.dumps(
            {"context": local, "recommendations": True, "winEstimate": False}))]
        assert asyncio.run(wire.ainvoke(msg)) == "fake"
        prompt, body = network[-1]
        assert "private" not in prompt.content + body.content
        clean = json.loads(body.content)["context"]
        expected = {"turn", "side", "kind", "history", "legalHeroes", "laneGaps"}
        if task.label.startswith("history"):
            expected.add("bpEvidence")
            assert clean["bpEvidence"].keys() == {"rows"}
            assert all(row["kind"] == "partner" and not {"lastSeen", "teams", "series"} & row.keys()
                       for row in clean["bpEvidence"]["rows"])
        assert clean.keys() == expected
        assert all(set(x) == {"side", "kind", "heroId", "hero", "lanes"} for x in clean["history"])
        msg[1].content = json.dumps({"context": {}})
        with pytest.raises(ValueError, match="快照"):
            asyncio.run(wire.ainvoke(msg))
    assert len(network) == 4
