"""完整统计只补频数，不能标记装得下的候选或泄漏目标。"""

import asyncio
import json
from contextlib import closing
from dataclasses import replace

import pytest

from assessment import density, panel
from assessment.cohorts import cohorts, connect
from assessment.ranking import indices
from assessment.responses import Reply
from assessment.retrieval import history


def test_every_candidate_has_the_same_columns_and_verified_counts():
    with closing(connect()) as db:
        tasks, references, _ = asyncio.run(density.plans(db, "finals"))
        _, sides, _ = history(db, cohorts(db, "finals")[0])
        index = indices(db, "finals")
    assert len(tasks) == len({density.Protocol.digest(t) for t in tasks}) == 90
    assert density.controls(tasks)["identical_contexts"] == 30
    assert {t.label for t in tasks[::3]} == set(density.LABELS)
    replies = {}
    for t in tasks:
        body = panel.public_payload(json.loads(t.snapshot), t.profiles)["context"]
        rows = body["bpEvidence"].get("candidateCounts", [])
        if t.label != "sparse":
            assert [h["id"] for h in rows] == [c["id"] for c in body["legalHeroes"]]
        else:
            assert not rows
        for row in rows:
            selected = [picks for _, _, _, picks in sides if row["id"] in picks]
            assert row["appearances"] == len(selected)
            if t.label == "partners":
                assert row["together"] == [sum(a["heroId"] in picks for picks in selected)
                                           for a in body["history"] if a["kind"] == "pick" and a["side"] == "red"]
            else:
                assert "together" not in row
        replies[density.Protocol.digest(t)] = Reply(status="ok", ids=sorted(panel.finishers(t.case.context))[:3], ms=2)
    report = density.grade(index, references, tasks, replies)
    assert report["overall"]["paired"]["both_gain"]["rank"]["mean"] == 0
    assert report["shortlist"]["paired"]["partner_gain"]["selection"]["mean"] == 0
    assert report["overall"]["arms"]["partners"]["rank"]["n"] == 27
    rich = next(t for t in tasks if t.label == "partners")
    invalid = ((0, (0, 0, 0, 1)), *rich.profiles[1:])
    with pytest.raises(ValueError, match="非负"):
        density.Protocol.digest(replace(rich, profiles=invalid))
    with pytest.raises(ValueError, match="统计列"):
        density.Protocol.digest(replace(rich, profiles=((1, ()), *rich.profiles[1:])))
    with pytest.raises(ValueError):
        density.Protocol.digest(replace(rich, profiles=rich.profiles[:-1]))
