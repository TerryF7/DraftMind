"""尝试一。交换同队同类行动，寻找真实手序无法识别的反例。"""

import argparse
import json
from collections import Counter
from contextlib import closing
from itertools import combinations
from pathlib import Path

from data.kpl_dataset.release.bp_history import TURNS, blocked_by_pick, load_history
from data.kpl_dataset.release.bp_relations import WINDOWS
from datetime import date, timedelta

from .cohorts import connect, cohorts


def obeys_occupancy(heroes):
    occupied = set()
    for (_, kind), hero in zip(TURNS, heroes, strict=True):
        if hero in occupied:
            return False
        occupied.update(blocked_by_pick(hero) if kind == "pick" else [hero])
    return True


def ambiguous(heroes):
    # 所有位置不含额外时序证据时，交换同队同类动作不改变跨局、选手或赛果信息。
    window = {slot - 1: slots[0] for slots in WINDOWS for slot in slots}
    alternatives = set()
    for i, j in combinations(range(len(heroes)), 2):
        if TURNS[i] != TURNS[j] or window[i] == window[j]:
            continue
        candidate = list(heroes)
        candidate[i], candidate[j] = candidate[j], candidate[i]
        if obeys_occupancy(candidate):
            alternatives.update((i, j))
    return alternatives


def check():
    results = {}
    with closing(connect()) as db:
        for part in ("development", "finals"):
            total = Counter()
            for batch in cohorts(db, part):
                targets = batch.target
                history = load_history(
                    start=date.fromisoformat(targets[0].start[:10]),
                    before=date.fromisoformat(targets[-1].start[:10]) + timedelta(days=1),
                    league_id=batch.league, match_ids=tuple(sorted({g.match for g in targets})),
                )
                if not history or {g.game_id for g in history.drafts} != {g.id for g in targets}:
                    raise ValueError("当前普通局无法通过禁选规则检查")
                for game in history.drafts:
                    total["games"] += 1
                    total["actions"] += len(game.heroes)
                    tagged = db.execute("""
                        SELECT 1 FROM bp_actions WHERE game_id=? AND verified_order_from IS NOT NULL
                        UNION ALL SELECT 1 FROM bp_precedence WHERE game_id=?
                    """, (game.game_id, game.game_id)).fetchone()
                    if tagged:
                        total["requires_review"] += 1
                        continue
                    total["alternate_slot"] += len(ambiguous(game.heroes))
            results[part] = dict(total)
    return results


def rechecks(path):
    trials = [json.loads(row)["reads"] for row in path.read_text(encoding="utf-8").splitlines()]
    varied = [reads for reads in trials if any(r["bp"] != reads[0]["bp"] for r in reads)]
    return {"reviewed": len(trials), "changed": len(varied),
            "same_multiset": sum(all(sorted(r["bp"]) == sorted(reads[0]["bp"]) for r in reads)
                                 for reads in varied)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--observations", type=Path)
    args = parser.parse_args()
    print(check())
    if args.observations:
        print(rechecks(args.observations))
