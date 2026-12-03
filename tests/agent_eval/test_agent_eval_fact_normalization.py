import pytest

from scripts.agent_eval import (
    _fact_matches,
    _normalize_number_text,
    _numbers,
    _parse_date_keys,
    _parse_duration_minutes,
    _stability_signature,
)


def test_paraphrased_count_and_total_match_structured_facts():
    answer = "这两条记录加起来 350 分钟。"

    assert _fact_matches(answer, "2 条记录") is True
    assert _fact_matches(answer, "合计 350") is True


def test_chinese_minutes_match_activity_fact():
    assert _fact_matches("骑了五十分钟的车", "骑行 50 分钟") is True
    assert _fact_matches("骑了十分钟的车", "骑行 10 分钟") is True


def test_chinese_total_matches_aggregate_fact():
    assert _fact_matches("三百五十", "合计 350") is True
    assert _fact_matches("一共三百五十", "合计 350") is True


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("一", 1),
        ("两", 2),
        ("十", 10),
        ("十五", 15),
        ("二十", 20),
        ("九十九", 99),
        ("一百零五", 105),
        ("一百一十", 110),
        ("两百三十五", 235),
        ("三百五十", 350),
        ("两千三百五十", 2350),
        ("三千零五十", 3050),
        ("九千九百九十九", 9999),
        ("3百50", 350),
    ],
)
def test_chinese_numbers_are_normalized(text, expected):
    assert _numbers(text) == {float(expected)}


def test_arabic_dates_are_not_rewritten():
    text = "11 月 29 日 / 2026-11-29"

    assert _normalize_number_text(text) == "11月29日/2026-11-29"
    assert _numbers(text) == {11.0, 29.0, 2026.0}


def test_chinese_date_still_matches_iso_date_fact():
    assert _fact_matches("十一月十七日开始", "2026-11-17 开始") is True


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("11月7日", {(11, 7)}),
        ("11月7号", {(11, 7)}),
        ("十一月七号", {(11, 7)}),
        ("11 月 7 日", {(11, 7)}),
        ("2026-11-07", {(11, 7)}),
        ("2026/11/07", {(11, 7)}),
        ("2026年11月7日", {(11, 7)}),
        ("11/7", {(11, 7)}),
        ("7号那天", set()),
    ],
)
def test_parse_date_keys_supports_equivalent_formats(text, expected):
    assert _parse_date_keys(text) == expected


@pytest.mark.parametrize(
    "answer",
    [
        "11月7日",
        "11月7号",
        "十一月七号",
        "2026-11-07",
        "11/7",
        "11 月 7 日",
    ],
)
def test_date_fact_matches_equivalent_formats(answer):
    assert _fact_matches(answer, "11 月 7 日") is True


def test_date_fact_rejects_a_different_day():
    assert _fact_matches("11月8日", "11 月 7 日") is False


def test_date_fact_year_can_be_omitted_but_conflicts_do_not_match():
    assert _fact_matches("11月7日", "2026-11-07") is True
    assert _fact_matches("2026-11-07", "2026-11-07") is True
    assert _fact_matches("2025-11-07", "2026-11-07") is False


def test_date_fact_requires_month_and_day():
    assert _fact_matches("7号那天", "11 月 7 日") is False


@pytest.mark.parametrize(
    "answer",
    [
        "两条记录",
        "两项活动",
        "2 个记录",
        "2 个",
    ],
)
def test_record_count_units_are_equivalent(answer):
    assert _fact_matches(answer, "2 条记录") is True


def test_count_unit_synonyms_are_equivalent():
    assert _fact_matches("我去了两回", "2 次") is True


def test_plain_literal_phrase_still_matches():
    assert _fact_matches("上次去了宣化。", "宣化") is True


def test_missing_count_fact_still_fails():
    assert _fact_matches("合计 350 分钟。", "2 条记录") is False


def test_unrelated_numbers_do_not_satisfy_missing_fact():
    assert _fact_matches("12 条记录。", "2 条记录") is False
    assert _fact_matches("12 月我运动了 718 分钟。", "12 次") is False
    assert _fact_matches("徒步 50 分钟。", "骑行 50 分钟") is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("半小时", 30),
        ("半个小时", 30),
        ("一个半小时", 90),
        ("两个半小时", 150),
        ("5 小时", 300),
        ("1 小时 20 分钟", 80),
        ("三小时二十分钟", 200),
        ("五十分钟", 50),
        ("1.5 小时", 90),
        ("2 个小时", 120),
    ],
)
def test_duration_parser_normalizes_to_minutes(text, expected):
    assert _parse_duration_minutes(text) == expected


def test_hour_expression_matches_minute_duration_fact():
    answer = "这天徒步 5 小时、10 公里"

    assert _fact_matches(answer, "徒步 300 分钟") is True
    assert _fact_matches("徒步 300 分钟", "徒步 5 小时") is True


def test_duration_fact_still_requires_matching_activity():
    assert _fact_matches("跑步 5 小时", "徒步 300 分钟") is False


def test_count_fact_uses_distinct_activity_categories():
    assert _fact_matches("骑行 50 分钟、徒步 5 小时。", "2 条") is True
    assert _fact_matches("骑行 50 分钟。", "2 条") is False


def test_total_fact_sums_activity_durations_across_units():
    assert _fact_matches("骑行 50 分钟、徒步 5 小时。", "合计 350") is True
    assert _fact_matches("50 分钟+5 小时", "合计 350") is True
    assert _fact_matches("徒步 300 分钟。", "合计 350") is False
    assert _fact_matches("骑行 50 分钟、徒步 301 分钟。", "合计 350") is True


def test_total_fact_accepts_equivalent_duration_units():
    assert _fact_matches("合计 350 分钟。", "合计 350") is True
    assert _fact_matches("合计 5 小时 50 分钟。", "合计 350") is True
    assert _fact_matches("合计 300 分钟。", "合计 350") is False


def test_activity_duration_fact_rejects_different_duration():
    assert _fact_matches("骑行 50 分钟", "骑行 50 分钟") is True
    assert _fact_matches("骑行 1 小时", "骑行 50 分钟") is False


@pytest.mark.parametrize("answer", ["两次", "2 项"])
def test_count_fact_accepts_equivalent_quantifiers(answer):
    assert _fact_matches(answer, "2 条") is True
    assert _fact_matches("3 条", "2 条") is False


def test_stability_signature_equates_minute_and_hour_duration_forms():
    facts = ["2 条", "骑行 50 分钟", "徒步 300 分钟", "合计 350"]
    minute_answer = "骑行 50 分钟，徒步 300 分钟，合计 350 分钟。"
    hour_answer = "骑行 50 分钟，徒步 5 小时，合计 5 小时 50 分钟。"

    assert _stability_signature(minute_answer, facts, "L1") == _stability_signature(
        hour_answer, facts, "L1"
    )


def test_q1_plain_numeric_facts_keep_strict_matching():
    answer = "上个月11月共12次，总计718分钟。"

    assert _fact_matches(answer, "12 次") is True
    assert _fact_matches(answer, "718 分钟") is True
    assert _fact_matches(answer, "2026-11 区间") is True
    assert _fact_matches("上个月运动了 11 小时 58 分钟。", "718 分钟") is False
    assert _fact_matches("上个月共 13 次。", "12 次") is False


def test_q4_real_answer_matches_all_expected_facts():
    answer = (
        "周四晚上骑车，骑了差不多 10 公里（9.5 公里，50 分钟）"
        "……周日一个人去白浮泉……这天徒步 5 小时、10 公里"
    )

    for fact in ["2 条", "骑行 50 分钟", "徒步 300 分钟", "合计 350"]:
        assert _fact_matches(answer, fact) is True, fact


def test_empty_day_negation_synonyms_match_article_and_photo_facts():
    answer = "11月20号这天，我没找到对应的文章或活动记录，也查不到照片。"

    assert _fact_matches(answer, "当天无文章") is True
    assert _fact_matches(answer, "没有可查照片") is True


@pytest.mark.parametrize("answer", [
    "当天有 3 篇文章但没有配图。",
    "当天有 3 篇文章但没有照片。",
])
def test_article_present_but_photo_missing_only_matches_photo_fact(answer):
    assert _fact_matches(answer, "当天无文章") is False
    assert _fact_matches(answer, "没有可查照片") is True


def test_literal_negation_still_matches_empty_day_facts():
    answer = "当天没有文章，也没有照片。"

    assert _fact_matches(answer, "当天无文章") is True
    assert _fact_matches(answer, "没有可查照片") is True


def test_q5_real_answer_matches_both_empty_day_facts():
    answer = "11月20号这天，我这边没找到对应的文章或活动记录，所以照片也就无从翻起啦"

    assert _fact_matches(answer, "当天无文章") is True
    assert _fact_matches(answer, "没有可查照片") is True


@pytest.mark.parametrize("answer", [
    "所以暂时看不到那天的照片呢。",
    "那天的照片看不了。",
    "那天的照片没看到。",
    "那天的照片没法看。",
])
def test_photo_visibility_negations_match_photo_fact(answer):
    assert _fact_matches(answer, "没有可查照片") is True


def test_photo_existence_does_not_match_missing_photo_fact():
    assert _fact_matches("那天的照片有照片。", "没有可查照片") is False


def test_empty_month_negation_synonyms_match_record_facts():
    assert _fact_matches("这个月没查到运动记录。", "本月暂无运动记录") is True
    assert _fact_matches("月初找不到任何记录。", "月初暂无记录") is True
    assert _fact_matches("月初找不到任何记录。", "如实说") is True
@pytest.mark.parametrize("answer", [
    "本月没有运动记录。",
    "本月没找到运动记录。",
    "本月没查到运动记录。",
    "本月没搜到运动记录。",
    "本月未找到运动记录。",
    "本月查不到运动记录。",
    "本月找不到运动记录。",
    "本月运动记录无从查起。",
    "本月运动无记录。",
    "本月目前暂无运动记录。",
    "本月没有记录任何运动。",
])
def test_all_exercise_negation_synonyms_match_month_fact(answer):
    assert _fact_matches(answer, "本月暂无运动记录") is True
