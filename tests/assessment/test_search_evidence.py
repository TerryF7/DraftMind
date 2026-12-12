"""名单控制、同场排除和换权后的最坏回复。"""

from collections import Counter
from contextlib import closing

import pytest

from assessment import list_search, peer_search
from assessment.cohorts import cohorts, connect
from assessment.minimax import exact
from assessment.records import draft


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


def test_reweighting_must_reoptimize_last_pick_not_reuse_reference_order():
    from assessment.arena import Arena
    from assessment.contrasts import LANES

    a = Arena({str(h): {LANES[h % 5]: 1} for h in range(1, 6)}, Counter({str(h): 6-h for h in range(1, 6)}))
    red = {"1": {"2", "3"}, "2": {"1"}, "3": {"1"}}
    blue = {"4": {"5"}, "5": {"4"}}
    assert exact(a, red, blue, 17)[0] == (2 + 1) - (5 + 4)
    peers = Counter({"1": 1, "2": 2, "3": 5, "4": 4, "5": 3})
    swapped = exact(a, red, blue, 17, peer_counts=peers)
    assert swapped[0] == (4 + 3) - (1 + 5)
    moves = {"hot": 1, "rollout": 0, "uct": 1, "exact": 0}
    assert peer_search.residuals(swapped, moves, -1, 5)["exact_gain"] == pytest.approx(3/5)
    with pytest.raises(ValueError):
        peer_search.residuals(swapped, moves, 1, 0)


def test_peer_labels_exclude_every_game_from_same_series():
    with closing(connect()) as db:
        b = cohorts(db, "finals")[0]
        counts = peer_search.labels(db, [b])
        assert len(counts) == 8
        for mid, (_, freq, n) in counts.items():
            peers = [g for g in b.target if g.match != mid]
            assert len(peers) == n
            assert freq.total() == n * 10
            assert freq == Counter(h for g in peers for side in draft(db, g.id).picks for h in side)
