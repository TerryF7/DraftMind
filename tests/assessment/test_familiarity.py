"""合成选手履历和同位置互换的边界。"""

from types import SimpleNamespace

from assessment.familiarity import build
from assessment.records import Side


def test_two_heroes_known_by_a_single_player_only_count_once(monkeypatch):
    monkeypatch.setattr("assessment.familiarity.appearances",
                        lambda *_: [(1, "a", "p", ""), (1, "b", "p", ""), (1, "c", "old", "")])
    group = SimpleNamespace(reference=[SimpleNamespace(id=1, blue="t", red="s")])
    score = build(None, group)
    current = (Side("t", "S", frozenset("pqrst")), Side("s", "S", frozenset("uvwxy")))
    assert score(("abcde", "fghij"), current) == (3, 1)
    assert score(("abcde", "fghij"), current[::-1]) == (0, 0)
