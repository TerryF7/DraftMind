"""修订库与隔离副本上的集合、范围和时间反例。"""

import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from datetime import date

import pytest

from assessment import cohorts as data
from assessment.audit import audit, evidence_status, integrity, verify_evidence
from assessment.contrasts import reviewed, states
from data.kpl_dataset.release.bp_history import blocked_by_pick


def test_corrected_release_keeps_coverage_separate_from_verified_order():
    result = audit()
    assert result["integrity"]["checked_since_2020"] == 10027
    targets = [row["target"] for row in result["windows"] if row["split"] == "development"]
    assert sum(row["games"] for row in targets) == 129
    finals, = [row for row in result["windows"] if row["split"] == "finals"]
    assert finals["reference"]["games"] == 30
    assert (finals["target"]["games"], finals["target"]["actions"], finals["target"]["exact"]) == (35, 700, 0)
    assert not result["snapshot_checked"]


def test_league_patch_and_entire_series_are_isolated():
    with closing(data.connect()) as db:
        windows = data.cohorts(db)
        seen = set()
        for group, record in zip(windows, data.table("calendar.csv"), strict=True):
            assert group.reference[-1].start[:10] < group.target[0].start[:10]
            assert len({g.start[:10] for g in group.reference}) == 3
            first, last = group.reference[0].start[:10], group.target[-1].start[:10]
            assert record["patch"] < first < last < record["next_patch"]
            assert (date.fromisoformat(last) - date.fromisoformat(first)).days <= 8
            for part in (group.reference, group.target):
                matches = {g.match for g in part}
                assert not seen & matches
                seen.update(matches)
                for mid in matches:
                    all_ids = {row[0] for row in db.execute("SELECT game_id FROM games WHERE match_id=?", (mid,))}
                    assert all_ids == {g.id for g in part if g.match == mid}
        grades = {g.group for group in windows for g in group.target}
        assert grades == {"编号组", "S", "A", "B", "大师对精英"}


def test_membership_drift_late_evidence_and_duplicate_windows_are_rejected(monkeypatch):
    original = data.table
    with closing(data.connect()) as db:
        for field, value, reason in [("membership_sha256", "bad", "参赛小局"),
                                     ("target_overlaps", "a/b", "目标场次重叠"),
                                     ("reference_end", "2026-10-10 17:00:00", "重叠")]:
            rows = original("calendar.csv")
            rows[-1][field] = value
            monkeypatch.setattr(data, "table", lambda name: rows if name == "calendar.csv" else original(name))
            with pytest.raises(ValueError, match=reason):
                data.cohorts(db, "finals")
        rows = original("calendar.csv") * 2
        with pytest.raises(ValueError, match="重复进入"):
            data.cohorts(db, "finals")


def test_ordinary_game_needs_all_ten_matching_picks():
    with closing(data.connect()) as source, closing(sqlite3.connect(":memory:")) as copy:
        source.backup(copy)
        copy.row_factory = sqlite3.Row
        copy.execute("""
            DELETE FROM bp_actions WHERE action='pick' AND game_id=(
                SELECT game_id FROM games WHERE league_id='20260004' AND bo=5 LIMIT 1)
        """)
        with pytest.raises(ValueError, match="unmatched_picks"):
            integrity(copy)


def test_all_windows_recheck_bans_and_keep_verified_picks_in_later_games():
    rows = audit(include_replication=True)["windows"]
    assert len(rows) == 16 and not any(b["pool_issues"]["target"] for b in rows)
    issues = Counter(i for b in rows for i in b["pool_issues"]["reference"].values())
    assert issues == {"partial_bans": 3, "ban_against_spent": 1}
    with closing(data.connect()) as db:
        b = next(b for b in data.cohorts(db, "replication") if b.key.endswith("2026-07-26"))
        games = list(reviewed(db, b.reference))
        i = next(i for i, entry in enumerate(games) if entry[-1] == "ban_against_spent")
        first, played, _, _ = games[i]
        later, _, used, issue = games[i + 1]
        assert issue is None and later.match == first.match and later.number == first.number + 1
        for team, picks in zip((first.blue, first.red), played.picks, strict=True):
            j = (later.blue, later.red).index(team)
            assert all(blocked_by_pick(h) <= used[j] for h in picks)
        with pytest.raises(ValueError, match="ban_against_spent"):
            list(states(db, replace(b, target=b.reference)))


def test_pinned_evidence_detects_revisions_without_looking_at_match_outcomes():
    with closing(data.connect()) as source, closing(sqlite3.connect(":memory:")) as db:
        source.backup(db)
        batch, = data.cohorts(db, "finals")
        outside = data.cohorts(db, "development")[0].target[0]
        db.execute("UPDATE lineups SET player_name='合成名单变化' WHERE game_id=?", (outside.id,))
        db.execute("UPDATE games SET win_camp=3-win_camp WHERE game_id=?", (batch.target[0].id,))
        verify_evidence(db, [batch])
        db.execute("UPDATE lineups SET player_name='合成名单变化' WHERE game_id=? AND camp=1",
                   (batch.target[0].id,))
        updated, = data.cohorts(db, "finals")
        assert updated.fingerprint == batch.fingerprint
        status = evidence_status(db, updated)
        assert not status["target"]["matches"] and status["reference"]["matches"]
        with pytest.raises(ValueError, match="target"):
            verify_evidence(db, [updated])
        db.execute("UPDATE bp_actions SET hero_name='合成记录变化' WHERE game_id=?", (batch.reference[0].id,))
        with pytest.raises(ValueError, match="reference"):
            verify_evidence(db, [updated])
