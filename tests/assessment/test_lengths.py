"""长度匹配不看标签，未交付的对照组不计入排序。"""

import asyncio
from contextlib import closing

import pytest

from assessment import density, lengths
from assessment.cohorts import connect
from assessment.ranking import indices, original
from assessment.responses import Reply


def test_common_prefix_removes_extra_tail_without_changing_requested_labels():
    with closing(connect()) as db:
        tasks, references, _ = asyncio.run(density.plans(db, "finals"))
        index = density.align(indices(db, "finals"), references)
    samples = [original(index, t.case) for t in tasks]
    q, counts = next((q, c) for q, c in samples if not q.reason and len(q.board.choices) > 4)
    a = [h for h in q.board.choices if h != q.hidden][:3]
    b = [*a, q.hidden]
    values = lengths.contrasts(q, counts, a, b)
    assert values["native_gain"] > 0 and values["equal_gain"] == 0 and values["changed"] == 1
    assert values["before"] == values["after"]
    assert values["effect"] == -values["native_gain"]
    assert lengths.contrasts(q, counts, b, a)["rule"] == values["rule"]
    with pytest.raises(ValueError):
        lengths.contrasts(q, counts, [], b)
    replies = {}
    for t in tasks:
        valid = t.label != "frequency"
        replies[density.Protocol.digest(t)] = Reply(status="ok" if valid else "incomplete", ms=50,
                                                    ids=list(t.case.frequency)[:3] if valid else [])
    report = lengths.grade(index, tasks, replies, density.Protocol, density.PAIRS)
    assert report["frequency_gain"]["valid"] == 0
    assert report["frequency_gain"]["overall"]["equal_gain"]["mean"] is None
    assert report["both_gain"]["scorable"] == report["both_gain"]["valid"] == 27
    assert report["both_gain"]["overall"]["equal_gain"]["mean"] == 0
