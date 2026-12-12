"""一局中全有解不能提供二值排序。"""

from assessment.survival import summarize


def test_only_a_mix_of_outcomes_is_informative():
    totals = summarize([{"status": "ok", "options": 4, "safe": n} for n in (0, 1, 4)])
    assert totals["eligible"] == 3 and totals["informative"] == 1
