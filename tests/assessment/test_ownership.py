"""分数先固定，标签有歧义的目标局留在总分母。"""

import sqlite3
from contextlib import closing

from assessment.cohorts import cohorts, connect
from assessment.ownership import paired, summary


def test_constant_score_cannot_benefit_from_missing_labels():
    def constant(*_):
        return lambda picks, current: (0, 0)

    with closing(connect()) as db, closing(sqlite3.connect(":memory:")) as copy:
        db.backup(copy)
        copy.row_factory = sqlite3.Row
        batch = cohorts(db, "development")[0]
        complete = summary(list(paired(db, batch, constant)))
        assert complete["pairs"] > 0 and complete["baseline"]["mean"] == 0.5
        assert complete["proposal_decided"]["mean"] == 0
        assert complete["delta"]["mean"] == 0
        copy.execute("UPDATE lineups SET position_name=NULL")
        missing = summary(list(paired(copy, batch, constant)))
        assert missing["games"] == complete["games"]
        assert missing["pairs"] == 0 and missing["baseline"]["mean"] is None
