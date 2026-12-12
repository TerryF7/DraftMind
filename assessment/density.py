"""实验 39。在相同工作台提示下，仅改变合法池的参考计数覆盖。"""

import asyncio
import hashlib
import json
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass

from . import panel, shortlist
from .cohorts import cohorts, connect
from .conditional import from_games
from .ranking import indices
from .recommend import arguments, execute
from .responses import Workbench, key
from .retrieval import history

LABELS = ("sparse", "frequency", "partners")
PAIRS = {"frequency_gain": ("sparse", "frequency"), "partner_gain": ("frequency", "partners"),
         "both_gain": ("sparse", "partners")}
LIMIT = 2400


@dataclass(frozen=True)
class Trial(panel.Probe):
    profiles: panel.Profiles


def profile(context, counts, label):
    if label == "sparse":
        return ()
    if label not in LABELS:
        raise ValueError("未识别的统计条件")
    allies = [a.hero_id for a in context.history if a.kind == "pick" and a.side == context.side]
    return tuple((counts.seen[h.id], tuple(counts.together[a, h.id] for a in allies)
                  if label == "partners" else ()) for h in context.legal_heroes)


async def plans(db, split):
    probes, excluded = await panel.plans(db, split)
    # 稀疏检索与完整统计严格使用同一批实际纳入的参考局。
    references = {}
    for batch in cohorts(db, split):
        _, sides, _ = history(db, batch)
        counts = from_games([sorted(a[3]) + sorted(b[3])
                             for a, b in zip(sides[::2], sides[1::2], strict=True)])
        references.update({g.id: counts for g in batch.target})
    tasks = []
    for probe in probes:
        if probe.label != "history_long":
            continue
        c = probe.case
        for label in sorted(LABELS, key=lambda k: hashlib.sha256(f"coverage/{c.game.id}/{k}".encode()).digest()):
            extra = profile(c.context, references[c.game.id], label)
            tasks.append(Trial(label, c, probe.snapshot, probe.supported, extra))
    return tasks, references, excluded


class Protocol(Workbench):
    @staticmethod
    def digest(task):
        payload = panel.public_payload(json.loads(task.snapshot), task.profiles)
        body = [key(task), payload, panel.COUNTS_GUIDANCE, panel.ANONYMOUS, LIMIT, "full-counts-v1"]
        return hashlib.sha256(panel.canonical(body).encode()).hexdigest()

    @staticmethod
    async def ask(task, connection):
        return await panel.ask_anonymous(task, connection, LIMIT, task.profiles)


def controls(tasks):
    groups = defaultdict(set)
    for task in tasks:
        body = panel.public_payload(json.loads(task.snapshot), task.profiles)
        items = body["context"]["bpEvidence"].pop("candidateCounts", [])
        if len(items) != (0 if task.label == "sparse" else len(task.case.context.legal_heroes)):
            raise ValueError("统计没有完整覆盖候选池")
        groups[task.case.game.id].add(panel.canonical(body))
    if not all(len(v) == 1 for v in groups.values()):
        raise ValueError("三组除计数外的题面不相同")
    return {"identical_contexts": len(groups)}


def align(index, references):
    return {k: (q, references[k[0]], league) for k, (q, _, league) in index.items()}


def grade(index, references, tasks, replies):
    matched = align(index, references)
    report = panel.grade(matched, tasks, replies, protocol=Protocol, labels=LABELS, pairs=PAIRS)
    cases = {t.case.game.id: t.case for t in tasks}
    answers = shortlist.grouped_replies(tasks, replies, Protocol, LABELS)
    report["shortlist"] = shortlist.grade(matched, cases, answers, LABELS, PAIRS)["overall"]
    return report


if __name__ == "__main__":
    args = arguments(__doc__)
    with closing(connect()) as db:
        tasks, references, excluded = asyncio.run(plans(db, args.split))
        execute(tasks, excluded, args, controls,
                lambda items, replies: grade(indices(db, args.split), references, items, replies), protocol=Protocol)
