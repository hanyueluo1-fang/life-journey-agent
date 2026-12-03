from app.event_taxonomy import TAGS, sanitize_tags


def test_tags_are_the_six_agreed_categories_in_order():
    assert TAGS == ("出行", "工作", "饮食", "运动", "健康", "社交娱乐")


def test_sanitize_tags_keeps_legal_values_in_order_and_deduplicates():
    assert sanitize_tags(["出行", "社交娱乐", "出行"]) == ("出行", "社交娱乐")


def test_sanitize_tags_drops_non_strings_and_unknown_values():
    assert sanitize_tags(["出行", 3, None, "购物", "工作"]) == ("出行", "工作")


def test_sanitize_tags_rejects_non_list_input():
    assert sanitize_tags("出行") == ()
    assert sanitize_tags(("出行",)) == ()
    assert sanitize_tags({"tags": ["出行"]}) == ()
    assert sanitize_tags(None) == ()
