"""仅在开发集隔离工作台最大输出上限对推荐交付的影响。"""

import hashlib
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from statistics import median

from bpmind.coach import ModelConnection

from .cohorts import connect
from .estimates import interval
from .objectives import finishers
from .probes import Task, experiments
from .recommend import arguments, execute
from .responses import Reply, key

BASE, EXTRA = "cap_1200", "cap_2400"


@dataclass(frozen=True)
class OutputLimit:
    connection: ModelConnection
    limit: int

    def client(self):
        return self.connection.client()

    def chat_model(self, client, *, max_tokens):
        if max_tokens != 1200:
            raise ValueError("工作台默认上限已变化，请重新确认配对协议")
        return self.connection.chat_model(client, max_tokens=self.limit)


def configure(task, connection):
    return OutputLimit(connection, {BASE: 1200, EXTRA: 2400}[task.label])


def plans(db):
    originals, excluded = experiments(db, "development")
    tasks = []
    for item in originals:
        if item.label != "original":
            continue
        labels = [BASE, EXTRA]
        if hashlib.sha256(f"limit-1/{item.case.game.id}".encode()).digest()[0] & 1:
            labels.reverse()
        tasks.extend(Task(label, item.case) for label in labels)
    return tasks, excluded


def report(tasks, replies):
    groups = defaultdict(dict)
    errors = {BASE: Counter(), EXTRA: Counter()}
    for task in tasks:
        entry = replies[key(task)]
        errors[task.label][entry.status] += 1
        valid = int(entry.status == "ok")
        success = int(valid and entry.ids[0] in finishers(task.case.context))
        groups[task.case.game.id][task.label] = {
            "match": task.case.game.match, "valid": valid, "first": success, "ms": entry.ms,
            "if_valid": success if valid else None,
        }
    fields = ("valid", "first", "if_valid", "ms")
    estimates, latency = {}, {}
    for label in [BASE, EXTRA]:
        data = [pair[label] for pair in groups.values()]
        for field in fields:
            estimates[f"{label}_{field}"] = interval((r["match"], r[field]) for r in data)
        timed = [r["ms"] for r in data if r["ms"] is not None]
        latency[label] = median(timed) if timed else None
    for field in ("valid", "first", "ms"):
        estimates["gain_" + field] = interval(
            (p[BASE]["match"], p[EXTRA][field] - p[BASE][field]) for p in groups.values()
            if p[EXTRA][field] is not None and p[BASE][field] is not None)
    movement = Counter(f"{pair[BASE]['first']}->{pair[EXTRA]['first']}" for pair in groups.values())
    return {"overall": estimates, "status": errors, "median_ms": latency, "transitions": movement}


def controls(tasks):
    answers = {}
    for task in tasks:
        fitting = sorted(finishers(task.case.context))
        # 合成失败只发生在默认上限，检验交付、耗时和配对方向。
        response = (Reply(status="incomplete", ids=[], ms=100)
                    if task.label == BASE else Reply(status="ok", ids=fitting[:3], ms=150))
        answers[key(task)] = response
    return {"synthetic": report(tasks, answers)["overall"]}


if __name__ == "__main__":
    args = arguments(__doc__)
    if args.split != "development":
        raise SystemExit("诊断只在开发集运行")
    with closing(connect()) as db:
        tasks, excluded = plans(db)
    execute(tasks, excluded, args, controls, report, configure=configure)
