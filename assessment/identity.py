"""用合成响应检验名单合法性和精确复现是否足以评价末选。"""

import json
from collections import Counter
from contextlib import closing

from .cohorts import connect
from .objectives import finishers
from .scenarios import scenarios, valid_list


def controls(context):
    fitting = finishers(context)
    if not fitting:
        return None
    pool = {h.id for h in context.legal_heroes}
    good, poor = sorted(fitting), sorted(pool - fitting)
    if len(good) < 6 or len(poor) < 3:
        return None
    result = {}
    for name, a, b in [("same_good", good[:3], good[:3]), ("same_poor", poor[:3], poor[:3]),
                       ("different_good", good[:3], good[3:6])]:
        result[name] = {
            "valid": int(valid_list(a, pool) and valid_list(b, pool)),
            "same_first": int(a[0] == b[0]),
            "overlap": len(set(a) & set(b)) / len(set(a) | set(b)),
            "fits": int(set(a + b) <= fitting),
        }
    return result


def audit(db):
    totals = {name: Counter() for name in ("same_good", "same_poor", "different_good")}
    n = eligible = 0
    for scenario in scenarios(db, "development"):
        n += 1
        result = controls(scenario.context)
        if result:
            eligible += 1
            for key, row in result.items():
                totals[key].update(row)
    return {"games": n, "eligible": eligible, "totals": totals}


if __name__ == "__main__":
    with closing(connect()) as db:
        print(json.dumps(audit(db), indent=2))
