"""审计修订发布库、队伍与时间范围。默认只读，不发起网络请求。"""

import argparse
import hashlib
import json
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path

from .cohorts import DATABASE, LEAGUES, cohorts, connect, table
from .contrasts import reviewed
from .records import roster_coverage, verify_public


def _count(db, sql):
    return db.execute(sql).fetchone()[0]


def integrity(db):
    if _count(db, "PRAGMA quick_check") != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("发布库完整性或外键异常")
    checks = {
        "duplicate_slot": """
            SELECT count(*) FROM (SELECT match_id, game_number FROM games
            GROUP BY match_id,game_number HAVING count(*)<>1)""",
        "invalid_game": """
            SELECT count(*) FROM games WHERE league_id NOT LIKE '2019%' AND (
            date(series_start) IS NULL OR coalesce(win_camp,0) NOT IN (1,2) OR is_peak_showdown IS NULL
            OR coalesce(blue_team_id,'')='' OR coalesce(red_team_id,'')='' OR blue_team_id=red_team_id)""",
        "invalid_lineup": """
            SELECT count(*) FROM (SELECT g.game_id FROM games g LEFT JOIN lineups l USING(game_id)
            WHERE g.league_id NOT LIKE '2019%' GROUP BY g.game_id HAVING
            count(l.hero_id)<>10 OR sum(l.camp=1)<>5 OR sum(l.camp=2)<>5
            OR count(nullif(trim(l.player_name),''))<>10 OR count(nullif(trim(l.position_name),''))<>10)""",
        "unmatched_picks": """
            SELECT count(*) FROM (SELECT g.game_id FROM games g
            LEFT JOIN bp_actions a ON a.game_id=g.game_id AND a.action='pick'
            LEFT JOIN lineups l ON l.game_id=a.game_id AND l.hero_id=a.hero_id AND l.camp=a.camp
            WHERE g.league_id NOT LIKE '2019%' AND g.is_peak_showdown=0
            GROUP BY g.game_id HAVING count(l.hero_id)<>10 OR count(DISTINCT a.hero_id)<>10)""",
        "actions_in_blind_games": """
            SELECT count(*) FROM bp_actions JOIN games USING(game_id) WHERE is_peak_showdown=1""",
    }
    for name, query in checks.items():
        n = _count(db, query)
        if n:
            raise ValueError(f"{name} 异常记录数 {n}")
    result = dict(db.execute("""
        SELECT count(*) AS games, count(DISTINCT league_id) AS events, count(DISTINCT match_id) AS series,
            min(date(series_start)) AS first_date, max(date(series_start)) AS last_date,
            sum(league_id NOT LIKE '2019%') AS checked_since_2020 FROM games
    """).fetchone())
    result["corrections"] = dict(db.execute("""
        SELECT count(*) AS fields, count(DISTINCT game_id) AS games FROM data_corrections
    """).fetchone())
    result["repeated_lane_games_since_2020"] = _count(db, """
        SELECT count(DISTINCT game_id) FROM (
            SELECT game_id,camp FROM lineups JOIN games USING(game_id) WHERE league_id NOT LIKE '2019%'
            GROUP BY game_id,camp HAVING count(DISTINCT position_name)<5)
    """)
    return result


def coverage(db, games):
    ids = json.dumps([game.id for game in games])
    measures = dict(db.execute("""
        SELECT count(*) AS actions, count(verified_order_from) AS bounded,
               count(CASE WHEN verified_order_from=verified_order_to THEN 1 END) AS exact,
               count(CASE WHEN action='pick' THEN hero_id END) AS picks,
               count(CASE WHEN action='ban' THEN hero_id END) AS bans
        FROM bp_actions WHERE game_id IN (SELECT value FROM json_each(?))
    """, (ids,)).fetchone())
    return {
        "games": len(games), "series": len({g.match for g in games}),
        "first": games[0].start, "last": games[-1].start,
        "by_group": dict(Counter(g.group for g in games)), **measures,
    }


def input_digest(db, games):
    """只在离线审计读出场与禁选证据。忽略接口数组次序，不读取胜负。"""
    ids = json.dumps([g.id for g in games])
    payload = []
    for query in (
        """SELECT game_id, bp_coverage FROM games
           WHERE game_id IN (SELECT value FROM json_each(?)) ORDER BY game_id""",
        """SELECT game_id, camp, hero_id, player_name, position_name FROM lineups
           WHERE game_id IN (SELECT value FROM json_each(?)) ORDER BY game_id, camp, hero_id""",
        """SELECT game_id, camp, action, hero_id, hero_name, verified_order_from, verified_order_to
           FROM bp_actions WHERE game_id IN (SELECT value FROM json_each(?))
           ORDER BY game_id, camp, action, hero_id""",
        """SELECT p.game_id, a.hero_id, b.hero_id FROM bp_precedence p
           JOIN bp_actions a ON a.action_id=p.earlier_action_id AND a.game_id=p.game_id
           JOIN bp_actions b ON b.action_id=p.later_action_id AND b.game_id=p.game_id
           WHERE p.game_id IN (SELECT value FROM json_each(?)) ORDER BY p.game_id, a.hero_id, b.hero_id""",
    ):
        payload.append([tuple(r) for r in db.execute(query, (ids,))])
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def evidence_status(db, batch):
    schedule = "replication.csv" if batch.split == "replication" else "calendar.csv"
    record, = (r for r in table(schedule) if r["membership_sha256"] == batch.fingerprint)
    result = {}
    for k in ("reference", "target"):
        digest = input_digest(db, getattr(batch, k))
        result[k] = {"sha256": digest, "matches": digest == record[k + "_evidence_sha256"]}
    return result


def verify_evidence(db, batches):
    """只保护汇总报告的历史可比性。模型请求不依赖目标期摘要。"""
    for b in batches:
        for name, item in evidence_status(db, b).items():
            if not item["matches"]:
                raise ValueError(f"{b.key} {name} 的阵容或禁选证据已修订，请先运行数据审计")


def pool_issues(db, games):
    """每一场按战队消耗英雄。存疑局仍有完整 Pick 时可继续检查下局。"""
    return {game.id: issue for game, _, _, issue in reviewed(db, games) if issue}


def audit(path=DATABASE, snapshot=None, *, include_replication=False):
    with ExitStack() as stack:
        db = stack.enter_context(closing(connect(path)))
        evidence = stack.enter_context(closing(connect(snapshot))) if snapshot else None
        full = integrity(db)
        rows = []
        batches = cohorts(db, snapshot=evidence)
        if include_replication:
            batches += cohorts(db, "replication", snapshot=evidence)
        for batch in batches:
            verify_public(db, batch)
            rows.append({
                "key": batch.key, "split": batch.split, "stage": batch.stage,
                "reference": coverage(db, batch.reference), "target": coverage(db, batch.target),
                "evidence": evidence_status(db, batch),
                "pool_issues": {"reference": pool_issues(db, batch.reference),
                                "target": pool_issues(db, batch.target)},
                "same_team_players_seen": dict(Counter(roster_coverage(db, batch))),
            })
        events = {}
        for league in LEAGUES:
            events[league] = dict(db.execute("""
                SELECT count(*) AS games, sum(is_peak_showdown) AS blind,
                       sum(bp_coverage='count_complete') AS complete,
                       sum(bp_coverage='partial_reviewed') AS partial
                FROM games WHERE league_id=?
            """, (league,)).fetchone())
            events[league].update(dict(db.execute("""
                SELECT count(*) AS actions, count(verified_order_from) AS order_labels,
                       count(CASE WHEN verified_order_from=verified_order_to THEN 1 END) AS exact
                FROM bp_actions JOIN games USING(game_id) WHERE league_id=?
            """, (league,)).fetchone()))
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return {
        "release_sha256": digest, "integrity": full, "events": events, "windows": rows,
        "time_zone": "Asia/Shanghai", "snapshot_checked": snapshot is not None,
        "competition_version": "unknown",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--snapshot", type=Path, help="额外核对腾讯公告、赛程和比赛服版本状态")
    parser.add_argument("--include-replication", action="store_true", help="同时核对不重叠的双日复查窗口")
    args = parser.parse_args()
    report = audit(args.database, args.snapshot, include_replication=args.include_replication)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
