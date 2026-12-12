"""时间敏感性只允许从既有参考集删减。稀疏证据不能变成错误标签。"""

from contextlib import closing

import pytest

from assessment.cohorts import cohorts, connect
from assessment.contrasts import lane_reference
from assessment.objectives import finishers
from assessment.scenarios import scenarios
from assessment.sensitivity import audit_case, references, solutions


def test_removing_history_can_only_remove_evidence():
    with closing(connect()) as db:
        batch, = cohorts(db, "finals")
        with pytest.raises(ValueError, match="窗口外"):
            lane_reference(db, batch, include={batch.target[0].match})
        windows, omitted = references(db, batch)
        assert len(omitted) == 8
        for case in scenarios(db, "finals"):
            sets = [solutions(case, windows[str(n)])[0] for n in (1, 2, 3)]
            assert sets[0] <= sets[1] <= sets[2]
            assert sets[2] == (finishers(case.context) or set())


def test_one_supported_choice_need_not_make_the_question_eligible():
    with closing(connect()) as db:
        batch, = cohorts(db, "finals")
        windows, _ = references(db, batch)
        case = next(c for c in scenarios(db, "finals") if len(finishers(c.context) or ()) >= 3)
        choice = min(finishers(case.context))
        visible = {a.hero_id for a in case.context.history if a.kind == "pick"}
        reduced = {h: v for h, v in windows["3"].items() if h in visible or h == choice}
        assert solutions(case, reduced) == ({choice}, False)
        row = audit_case(db, case, windows, [reduced], choice)["windows"]["all_omissions"]
        assert row["eligible"] == 0 and row["choice_supported"] == 1
        lost = audit_case(db, case, windows, [{}], choice)["windows"]["all_omissions"]
        assert lost["choice_supported"] == 0 and lost["choice_if_possible"] is None
