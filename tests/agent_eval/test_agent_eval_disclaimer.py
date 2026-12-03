from scripts.agent_eval import _disclaimer_sentence_count, _fact_matches


DISCLAIMER_FACT = "免责≤1 句"


def test_two_disclaimer_words_in_one_sentence_pass():
    answer = "这只是按你近期规律估的，仅供参考。"

    assert _fact_matches(answer, DISCLAIMER_FACT) is True


def test_disclaimer_words_in_two_sentences_fail():
    answer = "这只是按你近期规律估的。仅供参考。"

    assert _fact_matches(answer, DISCLAIMER_FACT) is False


def test_answer_without_disclaimer_words_passes():
    answer = "上次经期在 12月1日。"

    assert _fact_matches(answer, DISCLAIMER_FACT) is True


def test_single_disclaimer_word_in_one_sentence_passes():
    answer = "下次大概在 12月12日前后，仅供参考。"

    assert _fact_matches(answer, DISCLAIMER_FACT) is True


def test_disclaimer_words_split_by_newline_fail():
    answer = "这只是按你近期规律估的\n仅供参考。"

    assert _fact_matches(answer, DISCLAIMER_FACT) is False


def test_q3_real_answer_counts_only_real_disclaimer_sentence():
    answer = (
        "下次大概在 12 月 12 日前后（这几天都有可能）。"
        "这只是按你近期规律估的…仅供参考哈。"
    )

    assert _disclaimer_sentence_count(answer) == 1
    assert _fact_matches(answer, DISCLAIMER_FACT) is True


def test_two_independent_disclaimer_sentences_are_both_counted():
    answer = "这只是估算结果，仅供参考。具体时间请以实际为准。"

    assert _disclaimer_sentence_count(answer) == 2
    assert _fact_matches(answer, DISCLAIMER_FACT) is False
