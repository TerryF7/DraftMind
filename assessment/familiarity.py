"""同队选手近期使用的覆盖度能否改进纯队史对照？"""

from collections import defaultdict

from .ownership import run
from .records import appearances
from .structure import _matched


def build(db, batch):
    team = defaultdict(set)
    known = defaultdict(set)
    for game in batch.reference:
        for camp, hero, player, _ in appearances(db, game.id):
            name = game.blue if camp == 1 else game.red
            team[name].add(hero)
            known[name, hero].add(player)

    def score(picks, current):
        baseline, proposal = 0, 0
        for heroes, side in zip(picks, current, strict=True):
            baseline += len(team[side.team].intersection(heroes))
            players = sorted(side.players)
            options = [tuple(1 << i for i, p in enumerate(players) if p in known[side.team, hero])
                       for hero in heroes]
            proposal += _matched(tuple(sorted(options)))
        return baseline, proposal

    return score


if __name__ == "__main__":
    run(build)
