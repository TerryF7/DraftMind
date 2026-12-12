"""实验 13。同系列、相同双方五人和阵营下，高优先级选人能否区分胜负不同的两局。"""

import argparse
import json
from collections import Counter, defaultdict
from contextlib import closing
from itertools import combinations, groupby

from .cohorts import cohorts, connect
from .estimates import interval, mean
from .records import draft, squads, verify_public, won


def signal(db, batch):
    verify_public(db, batch)
    used = Counter()
    for game in batch.reference:
        record = draft(db, game.id)
        used.update(h for group in record.bans + record.picks for h in group)
    fixed = []
    for game in batch.target:
        blue, red = draft(db, game.id).picks
        diff = sum(used[h] for h in blue) - sum(used[h] for h in red)
        fixed.append((game, squads(db, game), diff))
    return fixed


def compare(games, labels):
    blocks = defaultdict(list)
    for game, people, score in games:
        blocks[people].append((game.id, score))
    directions, time = [], []
    matched = 0
    for block in blocks.values():
        for (gid, a), (hid, b) in combinations(block, 2):
            matched += 1
            outcome = labels[gid] - labels[hid]
            if not outcome:
                continue
            directions.append(0.5 if a == b else int((a - b) * outcome > 0))
            time.append(int(outcome < 0))
    return {
        "matched_games": sum(len(rows) for rows in blocks.values() if len(rows) >= 2),
        "matched_pairs": matched, "discordant": len(directions), "preference": mean(directions),
        "later_blue_win": mean(time),
    }


def series(db, batch):
    rows = signal(db, batch)
    labels = {g.id: won(db, g.id) for g, _, _ in rows}
    for name, values in groupby(rows, key=lambda r: r[0].match):
        games = list(values)
        yield {
            "match": name, "group": games[0][0].group, "league": batch.league,
            "games": len(games), **compare(games, labels),
        }


def summarize(rows):
    return {
        "series": len(rows),
        **{k: sum(r[k] for r in rows) for k in ("games", "matched_games", "matched_pairs", "discordant")},
        **{k: interval((r["match"], r[k]) for r in rows) for k in ("preference", "later_blue_win")},
    }


def evaluate(db, split):
    rows = [r for batch in cohorts(db, split) for r in series(db, batch)]
    return {
        "overall": summarize(rows),
        **{f"by_{k}": {v: summarize([r for r in rows if r[k] == v])
                        for v in sorted({r[k] for r in rows})} for k in ("league", "group")},
        "series": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, parser.parse_args().split), ensure_ascii=False, indent=2))
