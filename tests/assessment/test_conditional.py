"""搭档条件分布和打乱对照。"""

from contextlib import closing
from random import Random

import pytest

from assessment.cohorts import cohorts, connect
from assessment.conditional import distributions, evaluate, reference, statistics
from assessment.masking import masks


def test_shuffle_keeps_baselines_and_scores_are_probabilities():
    with closing(connect()) as db:
        window = cohorts(db, "development")[0]
        history = reference(db, window)
        observed, shuffled = statistics(history), statistics(history, Random(123))
        assert observed.camps == shuffled.camps and observed.seen == shuffled.seen
        assert observed.together != shuffled.together
        board = next(m.board for m in masks(db, window) if m.reason is None)
        for dist in distributions(board, observed).values():
            assert sum(dist.values()) == pytest.approx(1) and min(dist.values()) > 0
        observed.together.clear()
        dist = distributions(board, observed)
        assert dist["allies"] == pytest.approx(dist["popularity"])


def test_metrics_are_first_averaged_within_games():
    with closing(connect()) as db:
        out = evaluate(db, "development")
        report = out["overall"]
        assert report["games"] == 129 and report["slots"] + report["excluded"].total() == 1290
        assert report["gain"]["n"] == sum(r["eligible"] > 0 for r in out["games"])
        assert report["gain"]["mean"] == pytest.approx(report["popularity"]["mean"] - report["allies"]["mean"])
