"""合成名单只用来校验分母和差额拆分。"""

import pytest

from assessment import list_search


def test_cached_answers_do_not_receive_an_oracle_when_missing():
    values = {0: 3, 1: 4, 3: 7, 5: 6, 7: 1}
    for order in ([], [2, 4]):
        report = list_search.compare(values, order)
        assert not report["viable"] and not report["contains_optimum"] and "first" not in report
    order = [7, 5, 3]
    report = list_search.compare(values, order)
    assert report["first"] == report["rank_gap"] + report["list_gap"] == 6
    assert report["hot"] == 4 and report["hot_list"] == 0
    assert report["contains_optimum"] and not report["top_optimal"]
    assert list_search.compare(values, [2, 3])["any_viable"]
    with pytest.raises(ValueError, match="重复"):
        list_search.compare(values, [1, 1])
