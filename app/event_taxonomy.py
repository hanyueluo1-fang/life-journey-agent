"""公众号事件的分类标签定义。

分类只描述事项属于哪类生活场景，不表达消费金额、心情或家务。
边界规则：
- 出行：离开日常活动区域。京郊（怀柔/雁栖湖）、跨城（廊坊固安/宣化/张家口）
  和市内景点（奥森/海淀公园/白浮泉）都算出行；怀柔=出行，廊坊=出行。
- 工作：求职（投简历/面试/谈薪/offer）、项目开发、学习。
- 饮食：做饭、下馆子、吃席、外卖。
- 运动：骑行、跑步、爬山、散步、健身。
- 健康：经期、就医、身体不适、体检。
- 社交娱乐：家人/伴侣/朋友聚会、婚礼、麻将、掼蛋、电影、演唱会。

消费、心情、家务不单独立类；无法归入以上类别时允许留空。
"""

TAGS: tuple[str, ...] = ("出行", "工作", "饮食", "运动", "健康", "社交娱乐")


def sanitize_tags(raw: object) -> tuple[str, ...]:
    """过滤非字符串、非法值和重复标签，保留首次出现的顺序。"""
    if not isinstance(raw, list):
        return ()
    tags: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str) and item in TAGS and item not in seen:
            seen.add(item)
            tags.append(item)
    return tuple(tags)
