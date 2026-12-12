"""两次单手推荐形成的双选。仅根据模型实际采纳的首选更新局面。"""

import asyncio
from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment import double, responses
from assessment.cohorts import connect
from assessment.objectives import finishers
from data.kpl_dataset.release.bp_history import blocked_by_pick


@pytest.fixture(scope="module")
def sample():
    with closing(connect()) as db:
        tasks, edges, _ = double.plans(db, "development")
    return tasks[:3], edges


def test_options_equal_the_actual_second_hand_finishing_set(sample):
    tasks, edges = sample
    for t in tasks:
        for h, others in edges[t.case.game.id].items():
            next_context = double.follow_up(t, h).case.context
            assert next_context.history[:-1] == t.case.context.history
            assert next_context.history[-1].hero_id == h
            assert next_context.turn == 19
            assert not blocked_by_pick(h).intersection(x.id for x in next_context.legal_heroes)
            assert set(finishers(next_context) or ()) == others


def test_pairs_are_not_the_first_two_alternatives_in_one_list(sample):
    tasks, edges = sample
    result = double.controls(tasks, edges)
    assert not result["block_first"]["viable_18"]
    assert result["miss_second"]["viable_18"] == 1 and not result["miss_second"]["completed"]
    assert result["complete"]["completed"] == 1


def test_limit_and_resume_cover_both_stages_and_skip_impossible_first_moves(sample, tmp_path, monkeypatch):
    tasks, edges = sample
    args = SimpleNamespace(run="double", live=True, limit=4, jobs=1)
    calls = []

    async def answer(ctx, connection):
        if ctx.turn == 18:
            options = edges[tasks[len(calls)].case.game.id]
            allowed = {h for h, others in options.items() if bool(others) == bool(calls)}
        else:
            allowed = finishers(ctx)
        calls.append(ctx.turn)
        ids = sorted([h.id for h in ctx.legal_heroes], key=lambda h: h not in allowed)
        return responses.Reply(ids=ids[:3], status="ok", ms=0)

    monkeypatch.setattr(responses, "OUTPUT", tmp_path)
    monkeypatch.setattr(responses.model_store, "current",
                        lambda: SimpleNamespace(connection=SimpleNamespace(model="fake")))
    monkeypatch.setattr(responses, "answer", answer)
    partial = asyncio.run(double.run(args, tasks, edges))
    assert "overall" not in partial and calls == [18, 18, 18, 19]
    final = asyncio.run(double.run(args, tasks, edges))
    assert final["overall"]["completed"]["mean"] == pytest.approx(2 / 3)
    assert calls == [18, 18, 18, 19, 19]
    args.live, args.limit = False, None
    assert asyncio.run(double.run(args, tasks, edges)) == final
