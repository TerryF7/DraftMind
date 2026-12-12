"""离线检索审计只接受本窗口、现有锚点和当手候选。"""

from contextlib import closing

import pytest

from assessment.cohorts import connect
from assessment.retrieval import check, evaluate


def test_check_catches_a_changed_count_or_hidden_anchor():
    sample = [("b", "series", "2026-01-11", {"1", "2"}), ("r", "series", "2026-01-11", {"3"})]
    row = {"anchorIds": ["1"], "heroIds": ["2"], "turns": [], "hits": 1, "opportunities": 1,
           "baseHits": 1, "baseOpportunities": 2, "teams": 1, "series": 1,
           "lastSeen": "2026-01-11", "differencePp": 50.0}
    assert check(row, sample, {"1"}, {"2"}) == "2"
    with pytest.raises(ValueError, match="统计"):
        check({**row, "baseHits": 0}, sample, {"1"}, {"2"})
    with pytest.raises(ValueError, match="题面"):
        check(row, sample, {"3"}, {"2"})


def test_finals_evidence_is_not_equivalent_to_candidate_coverage():
    with closing(connect()) as db:
        result = evaluate(db, "finals")
    ref, = result["reference"]
    assert ref["exact"] == 0 and ref["included"] == ref["total"] == 30
    end = result["turns"][20]["overall"]
    assert 0 < end["any_usable"] < end["eligible"] <= end["games"]
    assert 0 < end["usable"] < end["viable"]
    assert end["ordered_rows"] == 0 and end["with_partner"] > end["any_usable"]
