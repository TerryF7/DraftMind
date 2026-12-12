"""定额查询的脱敏、计费边界、失败分母和同题对照。所有调用由合成响应替代。"""

import asyncio
import json
from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment import agent, ranking, responses
from assessment.cohorts import connect


@pytest.fixture(scope="module")
def dev():
    with closing(connect()) as db:
        return agent.questions(db, "development")[0], ranking.indices(db, "development")


def test_request_whitelist_and_query_budget():
    total = 0
    with closing(connect()) as db:
        for split in ("development", "replication", "finals"):
            questions, _ = agent.questions(db, split)
            total += len(questions)
            for item in questions:
                base = item.trial("blind").payload
                first = [r["id"] for r in base["candidates"][:3]]
                assert set(base) == {"allies", "opponents", "bans", "candidates"}
                for h in base["allies"] + base["opponents"]:
                    assert set(h) == {"name", "lanes"}
                assert len(base["bans"]) == 10 and all(isinstance(b, str) for b in base["bans"])
                for key in ("lookup", *agent.ARMS):
                    t = item.trial(key, first)
                    assert set(t.payload) == set(base)
                    assert t.game.id not in json.dumps(t.payload) and t.game.match not in json.dumps(t.payload)
                    rows = t.payload["candidates"]
                    assert len(rows) == len(base["candidates"])
                    found = []
                    for a, b in zip(rows, base["candidates"], strict=True):
                        assert set(b) == {"id", "name", "lanes"}
                        assert b.items() <= a.items()
                        assert set(a) <= {*b, "appearances", "together"}
                        assert ("appearances" in a) == (key != "blind")
                        if "together" in a:
                            assert len(a["together"]) == 4
                            assert 0 <= min(a["together"]) <= max(a["together"]) <= a["appearances"]
                            found.append(a["id"])
                    assert len(found) == (len(rows) if key == "full" else
                                          3 if key in ("popular", "random", "agent") else 0)
                    if key == "agent":
                        assert found == first
                with pytest.raises(ValueError, match="查询"):
                    item.trial("agent", [first[0]] * 3)
                with pytest.raises(ValueError, match="查询"):
                    item.trial("agent", ["99999999", *first[:2]])
    assert total == 210


class Synthetic:
    def __init__(self):
        self.model = "synthetic"
        self.calls = []
        self.plan = None

    def client(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def chat_model(self, client, *, max_tokens):
        assert max_tokens == agent.LIMIT
        return self

    def bind_tools(self, tools, **opts):
        assert tools == [agent.PartnerLookup] and opts["tool_choice"] == "PartnerLookup"
        self.plan = True
        return self

    def with_structured_output(self, schema, **opts):
        assert schema == agent.Order and opts["strict"]
        self.plan = False
        return self

    async def ainvoke(self, messages):
        assert len(messages) == 2 and messages[0].content == (agent.QUERY if self.plan else agent.RANK)
        payload = json.loads(messages[1].content)
        assert set(payload) == {"allies", "opponents", "bans", "candidates"}
        ids = [h["id"] for h in payload["candidates"][:3]]
        self.calls.append(payload)
        raw = SimpleNamespace(usage_metadata={"input_tokens": 10, "output_tokens": 4},
                              response_metadata={"status": "completed"})
        if self.plan:
            raw.tool_calls = [{"name": "PartnerLookup", "id": "synthetic",
                               "args": {"ids": ids if len(self.calls) != 1 else ids[:1] * 3}}]
            raw.invalid_tool_calls = []
            return raw
        return {"raw": raw, "parsed": agent.Order(ids=ids)}


def test_agent_is_stateless_and_failures_stay_in_paired_trials(dev, monkeypatch, tmp_path):
    items, index = dev
    cases = [item for item in items if not ranking.original(index, item.case)[0].reason][:3]
    monkeypatch.setattr(responses, "OUTPUT", tmp_path)
    fake = Synthetic()
    monkeypatch.setattr(responses.model_store, "current", lambda: SimpleNamespace(connection=fake))
    with pytest.raises(ValueError, match="离线"):
        asyncio.run(agent.measure(cases, "batch"))
    assert not fake.calls
    assert not asyncio.run(agent.measure(cases, "batch", live=True, limit=2, jobs=1))[1]
    assert not asyncio.run(agent.measure(cases, "batch", live=True, limit=2, jobs=1))[1]
    assert len(fake.calls) == 4
    info, result = asyncio.run(agent.measure(cases, "batch", live=True, jobs=1))
    assert info["query"]["status"] == {"invalid": 1, "ok": 2}
    assert len(fake.calls) == 20
    assert asyncio.run(agent.measure(cases, "batch")) == (info, result)
    assert len(fake.calls) == 20
    report = agent.grade(index, cases, *result)
    a = report["overall"]["arms"]["agent"]
    assert a["valid"]["mean"] == pytest.approx(2/3) and a["score"]["n"] == 2
    assert report["games"][0]["agent"]["fallback"] == 0.5
    assert report["games"][1]["agent"]["input"] == 20
    assert report["games"][1]["agent"]["output"] == 8
    pair = report["overall"]["paired"]["agent_fixed"]
    stats = report["overall"]["lookup"]
    assert stats["common"]["n"] == 2 and stats["same_gain"]["n"] + stats["changed_gain"]["n"] == 2
    assert pair["score"]["mean"] == 0 and pair["score"]["n"] == 2
    assert pair["fallback"]["n"] == 3
    assert all("synthetic" == json.loads(p.read_text())["model"] for p in tmp_path.glob("*.json"))
