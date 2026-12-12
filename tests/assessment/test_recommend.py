"""相同候选的因果扰动、成对分母和合成方法的区分度。"""

from collections import defaultdict
from contextlib import closing

import pytest

from assessment.cohorts import connect
from assessment.objectives import finishers
from assessment.probes import experiments
from assessment.recommend import controls, grade, synthetic
from assessment.responses import Reply, key
from assessment.scenarios import occupied


@pytest.fixture(scope="module")
def tasks():
    with closing(connect()) as db:
        items, dropped = experiments(db, "development")
    assert len(dropped) + sum(t.label == "original" for t in items) == 129
    return items


def test_interventions_preserve_the_pool_and_switch_the_gap(tasks):
    groups = defaultdict(dict)
    for t in tasks:
        groups[t.case.game.id][t.label] = t.case.context
    for variants in groups.values():
        base, rev = variants["original"], variants["reverse"]
        assert base.history == rev.history and base.legal_heroes[::-1] == rev.legal_heroes
        assert finishers(base) == finishers(rev)
        if "switch" not in variants:
            continue
        changed = variants["switch"]
        assert changed.legal_heroes == base.legal_heroes
        assert occupied([a.hero_id for a in base.history]) == occupied([a.hero_id for a in changed.history])
        pairs = [(a, b) for a, b in zip(base.history, changed.history, strict=True) if a != b]
        assert {(a.side, a.kind) for a, _ in pairs} == {("red", "pick"), ("blue", "ban")}
        assert all((a.side, a.kind) == (b.side, b.kind) for a, b in pairs)
        assert not finishers(base).intersection(finishers(changed))


def test_fixed_list_can_pass_order_control_but_fails_gap_control(tasks):
    results = controls(tasks)
    assert results["wrong"]["valid"]["mean"] == 1
    assert results["wrong"]["first"]["mean"] == 0
    assert results["fixed"]["reverse_both"]["mean"] == 1
    assert results["fixed"]["switch_both"]["mean"] == 0
    assert results["adapt"]["switch_both"]["mean"] == 1


def test_failures_are_retained_but_missing_calls_do_not_receive_a_score(tasks):
    subset = tasks[:3]
    assert subset[-1].label == "switch"
    answers = synthetic(subset, "adapt")
    answers[key(subset[0])] = Reply(status="timeout", ids=[], ms=25000)
    row, = grade(subset, answers)
    assert row["valid"] == row["first"] == row["reverse_both"] == row["switch_both"] == 0
    assert row["first_if_valid"] is None and row["same_id_if_valid"] is None
    del answers[key(subset[1])]
    with pytest.raises(KeyError):
        grade(subset, answers)
