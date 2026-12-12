"""合成对照中，相同次数的队友关系可以有不同的对手次数。"""

from fractions import Fraction
from types import SimpleNamespace

from assessment.partnership import build


def test_discount_common_opponents_and_preserve_side_symmetry(monkeypatch):
    games = [("ab", "cd"), ("ac", "be")]
    monkeypatch.setattr("assessment.partnership.draft",
                        lambda db, i: SimpleNamespace(picks=games[i]))
    score = build(None, SimpleNamespace(reference=[SimpleNamespace(id=i) for i in range(2)]))
    assert score(("ab", "xy"), ()) == (1, 0)
    assert score(("cd", "xy"), ()) == (1, Fraction(1, 3))
    assert score(("yx", "dc"), ()) == score(("cd", "xy"), ())
    assert score(("xy", "kl"), ()) == (0, 0)
