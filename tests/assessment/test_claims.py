"""明确陈述、错认阵营和假设措辞。使用合成局面。"""

from types import SimpleNamespace

from assessment.claims import check


def test_visible_statement_requires_exact_owner_and_kind():
    context = SimpleNamespace(
        side="red", legal_heroes=[SimpleNamespace(name="孙尚香")],
        history=[
            SimpleNamespace(hero="公孙离", side="red", kind="pick"),
            SimpleNamespace(hero="张飞", side="red", kind="pick"),
            SimpleNamespace(hero="鲁班大师", side="blue", kind="ban"),
        ],
    )
    assert check(context, "我方已选公孙离、张飞，鲁班大师已被Ban。") == [True, True, True]
    assert check(context, "蓝方已选公孙离，张飞已被禁用。红方已有孙尚香。") == [False, False, False]
    assert check(context, "若敌方已选公孙离，己方已有张飞，可考虑保护后排。") == []
    assert check(context, "己方已选张飞吗？") == []
    assert check(context, "张飞可以保护孙尚香，防止己方后排遭到切入。") == []
