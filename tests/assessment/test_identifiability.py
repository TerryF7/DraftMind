"""合成行动仅用于验证可识别性反例。"""

from assessment.identifiability import ambiguous, obeys_occupancy


def test_disjoint_heroes_admit_another_window_for_every_action():
    heroes = tuple(str(i) for i in range(101, 121))
    assert obeys_occupancy(heroes)
    assert ambiguous(heroes) == set(range(20))


def test_banning_one_form_before_a_pick_cannot_be_arbitrarily_postponed():
    heroes = [str(i) for i in range(101, 121)]
    heroes[0], heroes[4] = "581", "582"
    assert obeys_occupancy(heroes)
    heroes[0], heroes[11] = heroes[11], heroes[0]
    assert not obeys_occupancy(heroes)
