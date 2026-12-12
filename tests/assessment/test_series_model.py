"""检查模拟频数表没有真实后续、复核计数或身份信息。合成选择只用于验证对照。"""

from collections import Counter, defaultdict
from contextlib import closing

import pytest

from assessment import series_model as study
from assessment.cohorts import connect
from assessment.responses import Reply


@pytest.mark.parametrize("split", ["development", "replication", "finals"])
def test_only_visible_counts_change_and_all_arms_have_same_candidates(split):
    with closing(connect()) as db:
        tasks, cases, excluded = study.plans(db, split)
    result = study.controls(tasks, cases)
    assert len(cases) == result["eligible"] and len(tasks) == 3 * len(cases)
    assert len(cases) + len(excluded) == {"development": 129, "replication": 95, "finals": 35}[split]
    groups = defaultdict(dict)
    for t in tasks:
        groups[t.game.id][t.label] = t.payload
        assert t.size == 1 and t.game.number <= 4
        assert t.instructions == study.PROMPT
        assert set(t.payload) == {"allies", "opponents", "bans", "candidates"}
        assert all(set(h) == {"name", "lanes"} for h in t.payload["allies"] + t.payload["opponents"])
        assert all(isinstance(h, str) for h in t.payload["bans"])
        for item in t.payload["candidates"]:
            allowed = {"id", "name", "lanes", "appearances"}
            if t.label != "current":
                allowed.add("worlds")
                assert len(item["worlds"]) in (4, 6)
                assert all(type(n) is int and abs(n) < 1000 for n in item["worlds"])
            assert set(item) == allowed
            assert item["appearances"] == cases[t.game.id].weights[item["id"]]
    for arms in groups.values():
        assert set(arms) == set(study.ARMS)
        counts = [Counter(tuple(h["worlds"]) for h in arms[k]["candidates"]) for k in ("matrix", "shuffled")]
        assert counts[0] == counts[1]


def test_perfect_action_is_not_zero_worst_case_loss_and_timeout_kept_in_denominator():
    with closing(connect()) as db:
        tasks, cases, _ = study.plans(db, "finals")
        replies = {}
        for t in tasks:
            gaps = cases[t.game.id].forecast
            hero = (min if t.label == "matrix" else max)(gaps, key=gaps.get)
            replies[study.Protocol.digest(t)] = Reply(status="ok", ids=[hero], ms=7)
        report = study.grade(db, "finals", cases, tasks, replies)["overall"]
        assert report["arms"]["matrix"]["optimal"]["mean"] == 1
        assert report["paired"]["current"]["planned"]["mean"] > 0
        assert report["paired"]["rule"]["planned"]["mean"] == 0
        replies[study.Protocol.digest(tasks[0])] = Reply(status="timeout", ids=[], ms=None)
        after = study.grade(db, "finals", cases, tasks, replies)["overall"]
        assert after["arms"][tasks[0].label]["valid"]["n"] == len(cases)
        for label in (*study.ARMS, "hot", "rule"):
            assert after["arms"][label]["planned"]["n"] == len(cases)-1


def test_presented_table_with_ties_and_shifted_evidence_are_graded_separately():
    rows = [{"id": h, "appearances": n, "worlds": [3, 3]} for h, n in [("10", 7), ("2", 7), ("1", 6)]]
    assert study.prescribed(rows) == "2"
    with closing(connect()) as db:
        tasks, cases, _ = study.plans(db, "finals")
        replies = {}
        for t in tasks:
            rows = t.payload["candidates"]
            h = rows[0]["id"] if t.label == "current" else study.prescribed(rows)
            replies[study.Protocol.digest(t)] = Reply(status="ok", ids=[h], ms=1)
        arms = study.grade(db, "finals", cases, tasks, replies)["overall"]["arms"]
        assert arms["matrix"]["optimal"]["mean"] == arms["matrix"]["followed"]["mean"] == 1
        assert arms["shuffled"]["followed"]["mean"] == arms["shuffled"]["misled"]["mean"] == 1
        assert arms["shuffled"]["misled"]["n"] > 0
        assert arms["shuffled"]["optimal"]["mean"] < 1
        assert "followed" not in arms["current"]
