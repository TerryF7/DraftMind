"""实验 18。二值的必有可行末选，是否能给可满足分路需求的首选排序？"""

import json
from collections import Counter
from contextlib import closing

from .cohorts import connect
from .endgame import boards


def summarize(rows):
    eligible = [r for r in rows if r["options"]]
    return {
        "games": len(rows), "status": dict(Counter(r["status"] for r in rows)),
        "eligible": len(eligible), "safe": sum(r["safe"] for r in eligible),
        "options": sum(r["options"] for r in eligible),
        "informative": sum(0 < r["safe"] < r["options"] for r in eligible),
    }


def evaluate(db):
    rows = [{"league": case.league, "status": status, "options": len(data),
             "safe": sum(v.worst > 0 for v in data.values())}
            for case, data, status in boards(db, "development")]
    return {"overall": summarize(rows),
            "by_league": {v: summarize([r for r in rows if r["league"] == v])
                          for v in sorted({r["league"] for r in rows})}}


if __name__ == "__main__":
    with closing(connect()) as db:
        print(json.dumps(evaluate(db), ensure_ascii=False, indent=2))
