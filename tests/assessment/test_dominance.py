"""合成反例：组合一样多，失去的英雄不同，无法按集合比较。"""

from assessment.dominance import dominates
from assessment.exchange import Options


def test_identity_matters_and_ties_do_not_dominate():
    a = Options(frozenset("12"), frozenset({("a", "b")}))
    b = Options(frozenset("1"), frozenset({("a", "b")}))
    c = Options(frozenset("3"), frozenset({("b", "c")}))
    assert dominates(a, b) and not dominates(b, a)
    assert not dominates(a, a) and not dominates(a, c) and not dominates(c, a)
