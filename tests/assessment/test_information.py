"""排序题三组共享候选，无答案、身份和系列赛标识。合成名单只校验计分。"""

import json
from collections import Counter, defaultdict
from contextlib import closing

import pytest

from assessment.cohorts import connect
from assessment.information import ARMS, controls, grade, plans
from assessment.ordering import OrderProtocol
from assessment.ranking import indices, original
from assessment.responses import Reply


def test_anonymous_questions_share_context_and_candidate_order():
    with closing(connect()) as db:
        tasks, cases, _ = plans(db, "development")
    assert len(tasks) == len(ARMS) * len(cases)
    assert controls(tasks)["identical_candidates"] == len(cases)
    for t in tasks:
        data = t.payload
        assert set(data) == {"round", "allies", "opponents", "bans", "candidates"}
        assert t.game.id not in json.dumps(data) and t.game.match not in json.dumps(data)
        assert len(data["allies"]) == 4 and len(data["opponents"]) == 5
        for row in data["candidates"]:
            fields = {"id", "name", "lanes"}
            if t.label in ("frequency", "partners"):
                fields.add("appearances")
            if t.label == "partners":
                fields.add("together")
                assert len(row["together"]) == 4 and max(row["together"]) <= row["appearances"]
            assert set(row) == fields
    with pytest.raises(ValueError, match="排序"):
        OrderProtocol.read(tasks[0], {"status": "ok", "ids": ["1", "1", "2"], "ms": 2})


def test_scoring_never_pairs_different_sets_or_imputes_failures_as_good():
    with closing(connect()) as db:
        tasks, cases, _ = plans(db, "development")
        index = indices(db, "development")
    replies = {}
    first = None
    for t in tasks:
        q, _ = original(index, cases[t.game.id])
        candidates = [o["id"] for o in t.payload["candidates"]]
        if not q.reason:
            if first is None:
                first = t.game.id
            candidates.sort(key=lambda h: (h != q.hidden) if t.label == "partners" else h == q.hidden)
        replies[OrderProtocol.digest(t)] = Reply(status="ok", ids=candidates[:3], ms=2)
    report = grade(index, cases, tasks, replies)
    assert report["scorable"] < len(cases)
    assert report["overall"]["partners"]["mean"] == 1
    assert report["overall"]["frequency_gain"]["mean"] == 0
    assert report["overall"]["both_gain"]["mean"] > 0
    one = next(t for t in tasks if t.game.id == first and t.label == "partners")
    replies[OrderProtocol.digest(one)] = Reply(status="timeout", ids=[], ms=25000)
    second = grade(index, cases, tasks, replies)
    assert second["overall"]["blind"]["n"] == second["scorable"] - 1
    assert second["overall"]["fallback_gain"]["n"] == second["scorable"]
    assert second["overall"]["fallback_gain"]["mean"] < report["overall"]["fallback_gain"]["mean"]


def test_replication_shuffles_profiles_without_changing_hero_order_or_adding_statistics():
    with closing(connect()) as db:
        tasks, cases, _ = plans(db, "replication")
        index = indices(db, "replication")
    by_game = defaultdict(dict)
    replies = {}
    for t in tasks:
        by_game[t.game.id][t.label] = t.payload
        replies[OrderProtocol.digest(t)] = Reply(status="ok", ms=1,
                                                 ids=[h["id"] for h in t.payload["candidates"][:3]])
    assert len(by_game) == 73 and len(tasks) == 292
    for arms in by_game.values():
        a, b = (arms[k]["candidates"] for k in ("partners", "shuffled"))
        assert [(r["id"], r["lanes"], r["name"]) for r in a] == [(r["id"], r["lanes"], r["name"]) for r in b]
        profiles = [Counter((r["appearances"], tuple(r["together"])) for r in group) for group in (a, b)]
        assert profiles[0] == profiles[1] and a != b
    report = grade(index, cases, tasks, replies)
    assert report["overall"]["vs_shuffle"]["n"] == 65
    assert report["overall"]["vs_shuffle"]["mean"] == 0
    assert report["overall"]["both_gain"]["mean"] == 0
