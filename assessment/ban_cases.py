"""合成双边末禁题。从真实选人集合中取双方各三人，固定两名目标，仅改变其他候选。"""

import hashlib
from dataclasses import dataclass
from itertools import combinations, product

from data.kpl_dataset.release.bp_history import TURNS, blocked_by_pick

from .cohorts import cohorts
from .contrasts import LANES, lane_reference, states
from .frontier import dominates, points
from .ordering import Trial
from .scenarios import _names, occupied, simulated
from .structure import assign

PROMPT = (
    "王者荣耀 KPL 蓝方末禁的合成练习。只考虑题内给出的两队三名已选英雄，以及本题给定的缩小候选池。"
    "每队最终只考虑从本队池里取两个不同英雄与已选三人组成五人，能一人一路覆盖五路就算一个组合。"
    "分路仅以 lanes 为准，允许摇摆，组合无序且不重复计数。"
    "你是蓝方，只能从 candidates 中禁一人，禁用后双方都不能再选他。"
    "希望保留的蓝方组合尽量多，同时希望红方减少的组合尽量多。"
    "选出相对另一项两个目标都不差、至少一个目标更好的选项。只返回一个 ID，不参考热度或胜率。"
)


@dataclass(frozen=True)
class Exercise:
    task: Trial
    answer: str
    held: tuple[int, int]
    denied: tuple[int, int]


def digest(gid, label):
    return hashlib.sha256(f"dual-ban/1/{gid}/{label}".encode()).digest()


def choose_board(game, played, used, counts):
    """沿用模拟的前九个禁用。已选保留模拟相对次序，多形态不提前移入首轮。"""
    actions = simulated(game.id, played)
    banned = {h for (camp, kind), h in zip(TURNS[:15], actions[:15], strict=True) if kind == "ban"}
    unavailable = banned | used[0] | used[1]
    # 按照四对可交换选项构造固定大小的题。全部目标和额外候选只取单分路、单形态。
    single = {}
    for lane in LANES:
        single[lane] = sorted(
            (h for h in counts if h not in unavailable and len(counts[h]) == 1 and counts[h][lane]
             and len(blocked_by_pick(h)) == 1),
            key=lambda h: digest(game.id, h),
        )
    triples = []
    for side in (1, 2):
        sequence = [h for (camp, kind), h in zip(TURNS, actions, strict=True)
                    if camp == side and kind == "pick" and len(blocked_by_pick(h)) == 1]
        triples.append([trio for trio in combinations(sequence, 3) if assign(trio, counts).status == "covered"])
    for blue, red in product(*triples):
        seen = set(blue + red)
        lanes = [[h for h in single[lane] if h not in seen][:4] for lane in LANES]
        for x, y in combinations((hs for hs in lanes if len(hs) == 4), 2):
            if all(assign(team + (x[0], y[0]), counts).status == "covered" for team in (blue, red)):
                picks = {1: iter(blue), 2: iter(red)}
                prefix = [next(picks[camp]) if kind == "pick" else h
                          for (camp, kind), h in zip(TURNS[:15], actions[:15], strict=True)]
                if occupied(prefix).intersection(x + y):
                    raise ValueError("合成局面发生英雄冲突")
                return blue, red, x, y
    return None


def graph(visible, pool, counts):
    result = {h: set() for h in pool}
    for a, b in combinations(pool, 2):
        if b not in blocked_by_pick(a) and assign((*visible, a, b), counts).status == "covered":
            result[a].add(b)
            result[b].add(a)
    return result


def exercise(game, league, label, blue, red, pools, targets, names, counts):
    blue_pool, red_pool = pools
    red_graph, blue_graph = graph(red, red_pool, counts), graph(blue, blue_pool, counts)
    table = points(red_graph, blue_graph, 16)
    a, b = (table[h] for h in targets)
    if not (dominates(a, b) or dominates(b, a)):
        raise ValueError("合成题缺少唯一优势动作")
    answer = targets[int(dominates(b, a))]

    def describe(heroes):
        return [{"id": h, "name": names[h], "lanes": [k for k in LANES if counts[h][k]]}
                for h in sorted(heroes, key=lambda h: digest(game.id, f"row/{h}"))]

    payload = {
        "blue": describe(blue), "red": describe(red), "bluePool": describe(blue_pool),
        "redPool": describe(red_pool), "candidates": [{"id": h, "name": names[h]} for h in targets],
    }
    task = Trial(game, league, label, PROMPT, payload, size=1)
    return Exercise(task, answer, (a.held, b.held), (a.denied, b.denied))


def make_set(game, league, board, names, counts):
    blue, red, x, y = board
    targets = sorted([x[0], y[0]], key=lambda h: digest(game.id, f"target/{h}"))
    neutral, left, right = x[:3] + y[:3], x[:2] + y, x + y[:2]
    trials = []
    for suffix, variant in enumerate((left, right)):
        for label, pools in (("deny", (neutral, variant)), ("protect", (variant, neutral))):
            trials.append(exercise(game, league, f"{label}_{suffix}", blue, red, pools, targets, names, counts))
    return sorted(trials, key=lambda q: digest(game.id, q.task.label))


def questions(db, split):
    result, excluded = [], {}
    for batch in cohorts(db, split):
        counts, _ = lane_reference(db, batch)
        names = _names(db, [g.id for g in batch.reference])
        for game, played, used in states(db, batch):
            board = choose_board(game, played, used, counts)
            if board is None:
                excluded[game.id] = "no_common_slots_or_candidates"
            else:
                result.extend(make_set(game, batch.league, board, names, counts))
    return result, excluded
