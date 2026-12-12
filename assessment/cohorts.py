"""日历按比赛日切分，先固定人群，再允许评估器读取参考和目标标签。"""

import csv
import hashlib
import json
import sqlite3
from dataclasses import astuple, dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from data.kpl_dataset.release.hero_lanes import DATABASE

HERE = Path(__file__).parent
FINALS = "20260004"
LEAGUES = ("20260001", "20260003", FINALS)


def connect(path: Path = DATABASE):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table(name):
    with (HERE / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


@dataclass(frozen=True)
class Game:
    id: str
    match: str
    start: str
    number: int
    blue: str
    red: str
    blue_group: str
    red_group: str

    @property
    def group(self):
        return self.blue_group if self.blue_group == self.red_group else "大师对精英"


@dataclass(frozen=True)
class Cohort:
    league: str
    stage: str
    reference: tuple[Game, ...]
    target: tuple[Game, ...]
    overlaps: frozenset[tuple[str, str]] = frozenset()

    @property
    def key(self):
        return self.league + "/" + self.target[0].start[:10]

    @property
    def split(self):
        if self.league == FINALS:
            return "finals"
        return "replication" if len({g.start[:10] for g in self.reference}) == 2 else "development"

    @property
    def fingerprint(self):
        parts = [[astuple(g) for g in side] for side in (self.reference, self.target)]
        return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _groups(league, stage, first):
    result = {}
    for item in table("groups.csv"):
        if (item["league"], item["stage"]) != (league, stage):
            continue
        if not item["source"] or not item["published_on"] < first:
            raise ValueError("缺少赛段开始前可见的分组")
        for team in item["teams"].split():
            if team in result:
                raise ValueError(f"{league} {stage} 重复分配队伍 {team}")
            result[team] = item["division"]
    return result


def partition(db, league, stage, patch, next_patch, *, reference_days=3):
    """相邻国服调整日当天都不用。筛选比赛日后再按系列赛 ID 读完整 BO5。"""
    if league not in LEAGUES or not patch < next_patch or reference_days not in (2, 3):
        raise ValueError("不支持的赛事或调整日")
    days = [row[0] for row in db.execute("""
        SELECT DISTINCT date(series_start) AS day FROM games
        WHERE league_id=? AND stage=? AND bo=5 AND date(series_start)>? AND date(series_start)<?
        ORDER BY day DESC LIMIT 7
    """, (league, stage, patch, next_patch))]
    if not days:
        return None
    earliest = (date.fromisoformat(days[0]) - timedelta(days=8)).isoformat()
    days = sorted(day for day in days if day >= earliest)
    if len(days) <= reference_days:
        return None
    groups = _groups(league, stage, days[0])
    reference, target = [], []
    rows = db.execute("""
        SELECT game_id, match_id, series_start, game_number, blue_team_id, red_team_id,
               league_id, stage, bo, is_peak_showdown
        FROM games WHERE match_id IN (
            SELECT DISTINCT match_id FROM games WHERE league_id=? AND stage=? AND bo=5
            AND date(series_start) BETWEEN ? AND ?
        ) ORDER BY series_start, match_id, game_number
    """, (league, stage, days[0], days[-1]))
    starts, teams, numbers = {}, {}, {}
    for gid, mid, when, number, blue, red, label, round_name, bo, blind in rows:
        if ((label, round_name, bo, blind) != (league, stage, 5, 0) or when[:10] not in days
                or starts.setdefault(mid, when) != when or number != numbers.get(mid, 0) + 1
                or not blue or not red or blue == red or teams.setdefault(mid, {blue, red}) != {blue, red}):
            raise ValueError(f"{mid} 的赛程、队伍或局号不一致")
        numbers[mid] = number
        if stage == "常规赛第一轮":
            a = b = "编号组"
        else:
            a, b = groups.get(blue), groups.get(red)
            if not a or not b or (a != b if league != FINALS else {a, b} != {"大师", "精英"}):
                raise ValueError(f"{mid} 赛前分组不符")
        batch = reference if when[:10] < days[reference_days] else target
        batch.append(Game(gid, mid, when, number, blue, red, a, b))
    if not all(3 <= n <= 5 for n in numbers.values()):
        raise ValueError("BO5 场次不完整")
    return Cohort(league, stage, tuple(reference), tuple(target))


def verify_source(snapshot, cohort, record):
    """分析快照只提供公告范围、比赛服证据状态和完赛时间，不作为修订后比赛标签。"""
    changes = list(snapshot.execute("""
        SELECT DISTINCT effective_date, announcement_id FROM hero_change_history
        WHERE server='cn_live' AND effective_date BETWEEN ? AND ? ORDER BY 1,2
    """, (record["patch"], record["next_patch"])))
    expected = [(record[k], record[k + "_id"]) for k in ("patch", "next_patch")]
    if [tuple(r) for r in changes] != expected:
        raise ValueError(f"{cohort.key} 国服公告有变化")
    ends, target_ends = [], {}
    reference = {g.id for g in cohort.reference}
    for game in cohort.reference + cohort.target:
        row = snapshot.execute("""
            SELECT m.end_time, v.version_status FROM matches m
            JOIN games g USING(match_id) JOIN game_versions v USING(game_id)
            WHERE m.match_id=? AND g.game_id=? AND m.league_id=? AND m.stage_name=? AND m.start_time=?
              AND m.status=2 AND m.bo=5 AND m.in_latest_schedule=1 AND g.in_latest_schedule=1
        """, (game.match, game.id, cohort.league, cohort.stage, game.start)).fetchone()
        if not row or row[1] != "unknown" or not row[0] or row[0] <= game.start:
            raise ValueError(f"{game.id} 需要重新核对版本和赛程")
        if game.id in reference:
            ends.append(row[0])
        else:
            target_ends[game.match] = row[0]
    if max(ends) != record["reference_end"]:
        raise ValueError(f"{cohort.key} 完赛时间有变化")
    starts = {g.match: g.start for g in cohort.target}
    overlaps = {(a, b) for a in starts for b in starts if starts[a] < starts[b] <= target_ends[a]}
    if overlaps != cohort.overlaps:
        raise ValueError(f"{cohort.key} 目标场次的重叠关系有变化")


def cohorts(db, split=None, snapshot=None):
    if split not in (None, "development", "finals", "replication"):
        raise ValueError("未知的评估划分")
    repeat = split == "replication"
    seen = ({g.match for b in cohorts(db) for g in b.reference + b.target} if repeat else set())
    selected = []
    for record in table("replication.csv" if repeat else "calendar.csv"):
        if not repeat and split and split != ("finals" if record["league"] == FINALS else "development"):
            continue
        group = partition(db, record["league"], record["stage"], record["patch"], record["next_patch"],
                          reference_days=2 if repeat else 3)
        if repeat and (not group or group.league == FINALS or len({g.start[:10] for g in group.target}) != 1):
            raise ValueError("复查仅允许未入选的春夏三日窗口")
        if not group or group.fingerprint != record["membership_sha256"]:
            raise ValueError("参赛小局或时序已变化，请重新审计")
        if not group.reference[-1].start < record["reference_end"] < group.target[0].start:
            raise ValueError("参考场次与目标期重叠")
        starts = {g.match: g.start for g in group.target}
        overlaps = frozenset(tuple(item.split("/")) for item in record["target_overlaps"].split())
        if any(len(pair) != 2 or not set(pair) <= starts.keys() or starts[pair[0]] >= starts[pair[1]]
               for pair in overlaps):
            raise ValueError("目标场次重叠记录与赛程不符")
        group = replace(group, overlaps=overlaps)
        matches = {g.match for g in group.reference + group.target}
        if seen & matches:
            raise ValueError("同一场系列赛重复进入窗口")
        seen.update(matches)
        if snapshot is not None:
            verify_source(snapshot, group, record)
        selected.append(group)
    if not selected or sum(w.league == FINALS for w in selected) != int(split in (None, "finals")):
        raise ValueError("缺少开发或年度总决赛窗口")
    return selected
