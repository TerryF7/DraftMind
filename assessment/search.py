"""在相同续打次数下比较均分预算的蒙特卡洛推演和 UCT 树搜索。"""

import math
from dataclasses import dataclass, field
from itertools import islice
from random import Random

from .arena import ORDER, Position, bits


def options(arena, pos, width):
    return tuple(islice(bits(arena.choices(pos)), width))


def rollout(arena, pos, rng, width):
    """在有热度支持的前若干名内等概率续打。无历史后缀、无结果标签。"""
    while not pos.complete:
        allowed = options(arena, pos, width)
        if not allowed:
            break
        pos = arena.after_choice(pos, rng.choice(allowed))
    return arena.terminal(pos)


def sign(pos):
    return -1 if ORDER[pos.played][0] else 1


def flat(arena, pos, options_at_root, rng, budget, width):
    totals = dict.fromkeys(options_at_root, 0)
    visits = dict.fromkeys(options_at_root, 0)
    children = {i: arena.after_choice(pos, i) for i in options_at_root}
    for t in range(budget):
        i = options_at_root[t % len(options_at_root)]
        totals[i] += rollout(arena, children[i], rng, width)
        visits[i] += 1
    return max(options_at_root, key=lambda i: sign(pos) * totals[i] / visits[i])


@dataclass(slots=True)
class Node:
    position: Position
    actions: tuple[int, ...]
    children: dict = field(default_factory=dict)
    total: float = 0.0
    visits: int = 0

    def select(self):
        factor = sign(self.position)
        log_term = 2 * math.log(self.visits)
        return max(self.children.values(),
                   key=lambda n: factor * n.total / n.visits + math.sqrt(log_term / n.visits))


def uct(arena, pos, options_at_root, rng, budget, width):
    """所有节点记录蓝方视角的回报。选择时按行动方定符号，支持连续两手。"""
    root = Node(pos, options_at_root)
    # 用剩余选人数和最高单人出场数给正常收益差设上界，无解方固定为最差。
    n = max(sum(side == camp and pick for side, pick in ORDER[pos.played:]) for camp in (0, 1))
    bound = max(n * arena.weights[0], 1)
    for _ in range(budget):
        node, path = root, [root]
        while node.actions:
            if len(node.children) < len(node.actions):
                move = node.actions[len(node.children)]
                state = arena.after_choice(node.position, move)
                node.children[move] = Node(state, options(arena, state, width))
                node = node.children[move]
                path.append(node)
                break
            node = node.select()
            path.append(node)
        value = rollout(arena, node.position, rng, width)
        payoff = math.copysign(1, value) if abs(value) == arena.failure else (value - pos.value) / bound
        for visited in path:
            visited.total += payoff
            visited.visits += 1
    return max(root.children, key=lambda i: (root.children[i].visits,
                                             sign(pos) * root.children[i].total / root.children[i].visits))


def decide(arena, pos, policy, seed, *, budget=96, width=6):
    """仅限制搜索宽度，不改变规则池。精确对照保留所有首手供核查截断损失。"""
    if policy not in ("hot", "rollout", "uct") or width < 1 or budget < width:
        raise ValueError("策略未知或预算不足以访问首层")
    actions = options(arena, pos, width)
    if not actions:
        return None
    if policy == "hot" or len(actions) == 1 or pos.played == len(ORDER) - 1:
        return actions[0]
    solver = uct if policy == "uct" else flat
    return solver(arena, pos, actions, Random(seed), budget, width)
