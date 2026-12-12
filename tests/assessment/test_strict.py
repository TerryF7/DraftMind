"""合成分路用例。"""

from assessment.contrasts import LANES
from assessment.strict import strict


def test_strict_excludes_missing_roles_and_treats_like_roles_equally():
    roles = {h: {LANES[i % 5]} for i, h in enumerate("abcdefghij")}
    assert strict(("abcde", "fghij"), roles) == strict(("fbcde", "aghij"), roles) == 2
    assert strict(("gbcde", "fahij"), roles) == 0
    del roles["a"]
    assert strict(("abcde", "fghij"), roles) is None
