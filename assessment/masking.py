"""终局阵容集合遮一人。可行池只依赖可见的九名英雄、禁用、往局消耗和冻结分路。"""

from dataclasses import dataclass

from data.kpl_dataset.release.bp_history import blocked_by_pick

from .cohorts import Game
from .contrasts import lane_reference, states
from .structure import assign


@dataclass(frozen=True)
class Board:
    game: Game
    camp: int  # 0 蓝方，1 红方
    allies: tuple[str, ...]
    enemies: tuple[str, ...]
    choices: tuple[str, ...]


@dataclass(frozen=True)
class Mask:
    board: Board
    hidden: str
    reason: str | None


def pool(allies, enemies, banned, spent, counts):
    """不传入遮住的英雄。禁一种形态只禁该种，选一种形态则整组不可用。"""
    if len(allies) != 4 or len(enemies) != 5:
        raise ValueError("只支持四名队友和五名对手")
    if assign(allies, counts).status != "covered":
        return None
    blocked = set(banned) | spent
    for hero in allies + enemies:
        blocked.update(blocked_by_pick(hero))
    return tuple(h for h in sorted(counts, key=int)
                 if h not in blocked and assign(allies + (h,), counts).status == "covered")


def masks(db, batch, *, include=None):
    counts, _ = lane_reference(db, batch, include=include)
    for game, draft, used in states(db, batch):
        for camp, own in enumerate(draft.picks):
            opponents = draft.picks[1 - camp]
            for held in own:
                allies = tuple(x for x in own if x != held)
                options = pool(allies, opponents, draft.bans[0] + draft.bans[1], used[camp], counts)
                board = Board(game, camp, allies, opponents, options or ())
                if options is None:
                    reason = "visible_unresolved"
                elif held not in options:
                    reason = "unseen_or_unsupported"
                elif len(options) < 2:
                    reason = "no_alternative"
                else:
                    reason = None
                yield Mask(board, held, reason)
