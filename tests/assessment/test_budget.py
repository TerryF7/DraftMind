"""配对实验只能改变输出上限，不能挑选已经失败的请求。"""

from contextlib import closing
from types import SimpleNamespace

import pytest

from assessment.budget import BASE, EXTRA, configure, controls, plans
from assessment.cohorts import connect


def test_limit_is_the_only_override_and_tasks_are_paired():
    with closing(connect()) as db:
        tasks, _ = plans(db)
    dummy = SimpleNamespace(client=lambda: "client", chat_model=lambda _, max_tokens: max_tokens)
    assert {tasks[i].label for i in range(0, len(tasks), 2)} == {BASE, EXTRA}
    for a, b in zip(tasks[::2], tasks[1::2], strict=True):
        assert a.case is b.case and a.label != b.label
        for task in (a, b):
            adapter = configure(task, dummy)
            assert adapter.client() == "client"
            assert adapter.chat_model("client", max_tokens=1200) == (1200 if task.label == BASE else 2400)
    with pytest.raises(ValueError, match="上限"):
        configure(tasks[0], dummy).chat_model("client", max_tokens=1000)
    report = controls(tasks[:6])["synthetic"]
    assert report["gain_first"]["mean"] == 1 and report["gain_ms"]["mean"] == 50
