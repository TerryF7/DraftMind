"""离线汇总应独立于本机配置，按实际成功子集配对基线。"""

import asyncio
from contextlib import closing
from types import SimpleNamespace

from assessment import responses
from assessment.__main__ import scorecard
from assessment.cohorts import connect
from assessment.continuations import preferred
from assessment.objectives import finishers
from assessment.probes import experiments


def test_only_successful_cases_contribute_to_the_conditional_baseline(tmp_path, monkeypatch):
    monkeypatch.setattr(responses, "OUTPUT", tmp_path)
    monkeypatch.setattr(responses.model_store, "current",
                        lambda: SimpleNamespace(connection=SimpleNamespace(model="fake")))

    async def answer(ctx, _):
        ids = sorted(finishers(ctx))
        # 让服务只在热度首选也可补位时返回名单，制造子集偏移。
        if ctx.model_dump_json() not in deliver:
            return responses.Reply(status="invalid", ids=[], ms=0)
        return responses.Reply(status="ok", ids=ids[:3], ms=0)

    with closing(connect()) as db:
        tasks, _ = experiments(db, "finals")
        deliver = {t.case.context.model_dump_json() for t in tasks
                   if preferred(t.case.frequency) in finishers(t.case.context)}
        monkeypatch.setattr(responses, "answer", answer)
        asyncio.run(responses.collect(tasks, responses.journal_path("fake"), live=True))

        def offline():
            raise AssertionError("汇总不应读取模型凭证")

        monkeypatch.setattr(responses.model_store, "current", offline)
        page = scorecard(db, "finals", {"pick": "fake"})
    lines = page.splitlines()
    row = next(s for s in lines if s.startswith("| 末选首选补齐"))
    assert "43.33% | 43.33% | 100.00%（13 局） | 100.00%" in row
    assert "0/700" in page and "345/350" in page
    assert any("| 双选连续补齐 ↑ | 31/35 | — | 12.90% | — | —" in s for s in lines)
