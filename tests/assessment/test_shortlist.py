"""合成全排列复核选入项、顺序项和依赖标签的重排上界。"""

from itertools import permutations
from statistics import fmean

import pytest

from assessment.ranking import concordance
from assessment.shortlist import decompose, summary


@pytest.mark.parametrize("ids", ["abc", "bdx", "dcabe", "xy", "xzabc"])
def test_exact_decomposition_and_ties(ids):
    scores = {"a": 3, "b": 2, "c": 2, "d": 0, "e": 4}
    pool = tuple(scores)
    for hidden in pool:
        result = decompose(pool, hidden, ids, scores)
        values, ordered = [], []
        for order in permutations(ids):
            value = concordance(pool, hidden, order)
            values.append(value)
            points = [scores[h] for h in order if h in scores]
            if points == sorted(points, reverse=True):
                ordered.append(value)
        assert result["ceiling"] == pytest.approx(max(values))
        assert result["random_order"] == pytest.approx(fmean(values))
        assert result["reranked"] == pytest.approx(fmean(ordered))
        assert result["selection"] + result["ordering"] == pytest.approx(result["model"] - 0.5)
        assert result["headroom"] >= 0 and result["fit"] == len(set(ids) & scores.keys()) / len(ids)
        if hidden not in ids:
            assert result["headroom"] == result["ordering"] == result["rerank_gain"] == 0


def test_only_valid_pairs_compare_order_and_selection():
    scores = {"a": 3, "b": 2, "c": 1, "d": 0}
    first = decompose(tuple(scores), "a", "cba", scores)
    second = decompose(tuple(scores), "a", "abc", scores)
    neither = decompose(tuple(scores), "a", "bcd", scores)
    rows = [{"match": "A", "x": first, "y": second}, {"match": "B", "x": neither, "y": None}]
    result = summary(rows, ["x", "y"], {"gain": ("x", "y")})
    assert result["arms"]["x"]["model"]["n"] == 2 and result["arms"]["y"]["model"]["n"] == 1
    paired = result["paired"]["gain"]
    assert paired["model"]["n"] == 1
    assert paired["selection"]["mean"] == 0
    assert paired["model"] == paired["ordering"]
    with pytest.raises(ValueError):
        decompose(("a", "b"), "a", "ab", scores)
