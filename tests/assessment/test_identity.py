"""合成推荐中，名单相同与补位成功可以完全独立。"""

from contextlib import closing

from assessment.cohorts import connect
from assessment.identity import audit


def test_stable_failure_can_score_above_two_different_solutions():
    with closing(connect()) as db:
        result = audit(db)
    assert result["eligible"] > 0
    stable = result["totals"]["same_poor"]
    varied = result["totals"]["different_good"]
    assert stable["valid"] == varied["valid"] == result["eligible"]
    assert stable["overlap"] > varied["overlap"] and stable["fits"] < varied["fits"]
