"""同位置互换的配对比较。只评价近期选择的可区分性。"""

import argparse
import json
from contextlib import closing

from .cohorts import cohorts, connect
from .contrasts import alternatives, diagnostic_labels, states
from .estimates import interval, mean
from .records import squads, verify_public


def preference(actual, swapped):
    return 0.5 if actual == swapped else float(actual > swapped)


def paired(db, batch, build):
    verify_public(db, batch)
    score = build(db, batch)
    for game, played, used in states(db, batch):
        current = squads(db, game)
        original = score(played.picks, current)
        variants = [(left, right, score(swap, current))
                    for left, right, swap in alternatives(played.picks, used)]
        # 分组后不能再改变打分。目标局分路标签不向打分器开放。
        labels = diagnostic_labels(db, game.id)
        comparisons = [(preference(original[0], pair[0]), preference(original[1], pair[1]))
                       for left, right, pair in variants if labels and labels[left] == labels[right]]
        baseline, proposal = [mean([v[i] for v in comparisons]) for i in range(2)]
        yield {
            "game": game.id, "match": game.match, "league": batch.league, "group": game.group,
            "pairs": len(comparisons), "baseline": baseline, "proposal": proposal,
            "baseline_decided": mean([int(a != 0.5) for a, _ in comparisons]),
            "proposal_decided": mean([int(b != 0.5) for _, b in comparisons]),
            "different": mean([int(a != b) for a, b in comparisons]),
            "delta": proposal - baseline if comparisons else None,
        }


def summary(rows):
    fields = ("baseline", "proposal", "baseline_decided", "proposal_decided", "different", "delta")
    return {
        "games": len(rows), "pairs": sum(r["pairs"] for r in rows),
        **{key: interval((r["match"], r[key]) for r in rows) for key in fields},
    }


def evaluate(db, build, split):
    rows = [row for batch in cohorts(db, split) for row in paired(db, batch, build)]
    return {
        "split": split, "overall": summary(rows),
        **{f"by_{key}": {value: summary([r for r in rows if r[key] == value])
                          for value in sorted({r[key] for r in rows})} for key in ("league", "group")},
        "games": rows,
    }


def run(build):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "finals"), default="development")
    with closing(connect()) as db:
        print(json.dumps(evaluate(db, build, parser.parse_args().split), ensure_ascii=False, indent=2))
