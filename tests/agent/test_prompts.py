from app.agent.prompts import WECHAT_SYSTEM_PROMPT, WECHAT_SYSTEM_PROMPT_NORMAL


def test_wechat_system_prompt_keeps_behavior_constraints():
    required = [
        "不能作为事实证据",
        "不能直接沿用",
        "重新调工具",
        "回答今天的日期时使用本次请求提供的上海日期",
        "source_id 仅供核对，不写进回答",
        "查询最近一次运动时，用 get_latest_exercise",
        "search_articles",
        "get_article",
        "get_article_images",
        'search_events(category="出行")',
        "不要猜「出京/逃离北京」",
        "整体最多 9 条",
        "≥9 张必须给满 9 条",
        "不足 9 张全部给出",
        "只是文章插图",
        "按文章发表时间逐篇 get_article_images",
        "须先在回答里写当天事实（活动/运动等）",
        "图片只能补充",
        "禁止只给图片链接",
        "没文章或没配图时，当天只回答活动事实、不提照片",
        "多天区间不强制附图",
        "limit 取用户问的次数",
        "get_recent_periods(limit=2)",
        "推算",
        "免责",
        "经期运动再用返回起止日期 get_exercises",
        "end_date 为 null",
        "不能推断仍在经期",
        "minutes 为分钟",
        "旅行 days 为天，不计入运动总分钟",
        "字段缺失表示距离不适用，null 表示未记录",
        "summary",
        "空结果=无对应记录",
        "按日期范围全量查询",
        "truncated",
        "offset",
        "同一语义的换词重试不超过 2 次",
        "仍无证据就说明无法核实",
        "超出范围时说明当前能查什么",
    ]

    missing = [phrase for phrase in required if phrase not in WECHAT_SYSTEM_PROMPT]
    assert not missing, f"微信系统提示词缺少约束：{missing}"


def test_wechat_system_prompt_stays_compact_and_deduplicated():
    assert len(WECHAT_SYSTEM_PROMPT) <= 1600
    assert WECHAT_SYSTEM_PROMPT.count('search_events(category="出行")') == 1
    assert WECHAT_SYSTEM_PROMPT.count("整体最多 9 条") == 1


def test_wechat_normal_system_prompt_excludes_admin_capabilities():
    forbidden = [
        "get_article",
        "get_article_images",
        "search_articles",
        "search_events",
        "照片",
    ]

    leaked = [phrase for phrase in forbidden if phrase in WECHAT_SYSTEM_PROMPT_NORMAL]
    assert not leaked, f"普通账户提示词残留管理员能力：{leaked}"


def test_wechat_normal_system_prompt_keeps_core_constraints_and_boundary_words():
    required = [
        "日期锚点",
        "经期",
        "运动",
        "看不到",
        "记录里没有这项信息",
    ]

    missing = [
        phrase for phrase in required if phrase not in WECHAT_SYSTEM_PROMPT_NORMAL
    ]
    assert not missing, f"普通账户提示词缺少约束：{missing}"
