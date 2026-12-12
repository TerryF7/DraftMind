"""合成末禁题共享阵容和两个目标，刻意改变一方的替补。"""

import json
from collections import defaultdict
from contextlib import closing
from itertools import combinations, product

from assessment.ban_cases import questions
from assessment.cohorts import connect
from assessment.ordering import OrderProtocol
from assessment.priorities import controls, grade


def distinct(heroes):
    # 独立于位掩码的匹配核验，合成题只用两个单分路候选。
    return any(len(set(lanes)) == 5 for lanes in product(*(h["lanes"] for h in heroes)))


def test_same_targets_but_opposite_answers_and_costs():
    with closing(connect()) as db:
        items, excluded = questions(db, "development")
    assert len(items) // 4 + len(excluded) == 129
    assert len(items) // 4 > 0.8 * 129
    groups = defaultdict(dict)
    for q in items:
        t = q.task
        doc = t.payload
        assert t.game.id not in json.dumps(doc) and t.game.match not in json.dumps(doc)
        assert set(doc) == {"blue", "red", "bluePool", "redPool", "candidates"}
        assert len(doc["bluePool"]) == len(doc["redPool"]) == 6
        for side in ("blue", "red"):
            choices = doc[side + "Pool"]
            assert {x["id"] for x in doc["candidates"]} <= {x["id"] for x in choices}
            pairs = [{h["id"] for h in pair} for pair in combinations(choices, 2)
                     if distinct([*doc[side], *pair])]
            costs = tuple(sum(c["id"] in p for p in pairs) for c in doc["candidates"])
            if side == "blue":
                assert tuple(len(pairs) - v for v in costs) == q.held
            else:
                assert costs == q.denied
        groups[t.game.id][t.label] = q
    for items in groups.values():
        for kind, unchanged in (("deny", "bluePool"), ("protect", "redPool")):
            a, b = items[kind + "_0"], items[kind + "_1"]
            assert a.answer != b.answer
            for field in ("candidates", "blue", "red", unchanged):
                assert a.task.payload[field] == b.task.payload[field]


def test_controls_and_nonresponse_cannot_pass_complete():
    with closing(connect()) as db:
        items = questions(db, "development")[0][:12]
    summary = controls(items)
    assert summary["fixed"]["per_question"]["mean"] == 0.5
    for arm in ("deny", "protect"):
        assert summary[arm]["per_question"]["mean"] == 0.75
        assert summary[arm]["complete"]["mean"] == 0
    answers = {OrderProtocol.digest(q.task): q.answer for q in items}
    assert grade(items, answers)["overall"]["complete"]["mean"] == 1
    answers[OrderProtocol.digest(items[0].task)] = None
    report = grade(items, answers)["overall"]
    assert report["complete"]["mean"] == report["valid"]["mean"] == 2 / 3
