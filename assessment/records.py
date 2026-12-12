"""从发布库提取已确认动作的集合。人员是已知条件，英雄、分路和胜方分开读取。"""

import hashlib
import json
from dataclasses import dataclass
from itertools import groupby

from .cohorts import Game, FINALS, table


@dataclass(frozen=True)
class Side:
    team: str
    division: str
    players: frozenset[str]


@dataclass(frozen=True)
class Draft:
    picks: tuple[tuple[str, ...], tuple[str, ...]]
    bans: tuple[tuple[str, ...], tuple[str, ...]]


def squads(db, game: Game) -> tuple[Side, Side]:
    """条件复盘。只取本局双方身份集合，不向预测器透露选手分路或选用英雄。"""
    result = []
    for camp, team, group in [(1, game.blue, game.blue_group), (2, game.red, game.red_group)]:
        players = frozenset(row[0] for row in db.execute(
            "SELECT player_name FROM lineups WHERE game_id=? AND camp=?", (game.id, camp)
        ))
        if len(players) != 5 or not all(players):
            raise ValueError(f"{game.id} 缺少五人身份")
        result.append(Side(team, group, players))
    return tuple(result)


def draft(db, gid: str) -> Draft:
    rows = db.execute("""
        SELECT action,camp,hero_id FROM bp_actions WHERE game_id=?
        ORDER BY CAST(hero_id AS INTEGER)
    """, (gid,)).fetchall()
    picks, bans = [tuple(tuple(h for a, c, h in rows if a == kind and c == camp) for camp in (1, 2))
                   for kind in ("pick", "ban")]
    if (not all(h for _, _, h in rows) or len({h for _, _, h in rows}) != len(rows)
            or any(len(p) != 5 for p in picks) or any(len(b) > 5 for b in bans)
            or sum(map(len, picks + bans)) != len(rows)):
        raise ValueError(f"{gid} 的普通局禁选集合不一致")
    return Draft(picks, bans)


def won(db, gid):
    label, = db.execute("SELECT win_camp FROM games WHERE game_id=?", (gid,)).fetchone()
    if label not in (1, 2):
        raise ValueError(f"{gid} 缺少胜方")
    return int(label == 1)


def appearances(db, gid):
    return [tuple(row) for row in db.execute("""
        SELECT camp,hero_id,player_name,position_name FROM lineups WHERE game_id=?
        ORDER BY camp, hero_id
    """, (gid,))]


def digest(db, games):
    data = []
    for g in games:
        lineup = draft(db, g.id)
        data.append([g.id, g.blue, g.red, won(db, g.id), lineup.picks, lineup.bans, appearances(db, g.id)])
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def verify_public(db, batch):
    if batch.league != FINALS:
        return
    rows = table("reports.csv")
    sources = {r["match"]: r for r in rows}
    if len(sources) != len(rows) or sources.keys() != {g.match for g in batch.reference}:
        raise ValueError("公开战报与参考期不一致")
    for mid, series in groupby(batch.reference, key=lambda game: game.match):
        games = list(series)
        item = sources[mid]
        if not item["url"] or not games[0].start < item["published"] < batch.target[0].start:
            raise ValueError(f"{mid} 公开时间不符合参考期要求")
        if digest(db, games) != item["sha256"]:
            raise ValueError(f"{mid} 发布字段与公开战报核对版本不一致")


def roster_coverage(db, batch):
    people = {(s.team, p) for g in batch.reference for s in squads(db, g) for p in s.players}
    return [sum((s.team, p) in people for p in s.players)
            for g in batch.target for s in squads(db, g)]
