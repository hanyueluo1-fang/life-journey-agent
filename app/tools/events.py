from collections.abc import Awaitable, Callable
from typing import Any

from app.event_taxonomy import TAGS
from app.tools.exercise import DATE_SCHEMA
from app.tools.registry import ToolInputError, ToolSpec


def search_events_spec(
    handler: Callable[..., Awaitable[dict[str, Any]]],
) -> ToolSpec:
    async def search_events(
        start_date: str, end_date: str, keyword: str | None = None, offset: int = 0,
        category: str | None = None,
    ) -> dict[str, Any]:
        if start_date > end_date:
            raise ToolInputError("start_date 不得晚于 end_date。")
        if category is not None and category not in TAGS:
            raise ToolInputError(f"category 必须是以下之一：{'、'.join(TAGS)}。")
        return await handler(start_date, end_date, keyword, offset, category)

    return ToolSpec(
        name="search_events",
        label="查询指定日期范围的活动事件",
        description=(
            "按日期查询从公众号文章正文提取的活动事件，含起止两日，格式 YYYY-MM-DD。"
            "keyword 可选，用于匹配活动描述；category 可选，按事件分类标签过滤。"
            "问出行/离京/出去玩类问题优先用 category=出行，可再按日期缩小范围；"
            "category 与 keyword 可组合，都为空则按日期返回。按日期新到旧返回，一次最多 20 条。"
            "返回 items、total、truncated；items 中每条结果含 date、text、evidence 和 tags。"
            "total 是条件命中总数，truncated 表示当前页被截断；total 超过返回条数时可用 offset 翻页；items 为空表示该区间没有事件。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "start_date": DATE_SCHEMA,
                "end_date": DATE_SCHEMA,
                "keyword": {"type": "string", "minLength": 1},
                "category": {
                    "type": "string",
                    "enum": list(TAGS),
                    "description": "按分类标签过滤；可选",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "翻页用：上次返回 truncated=true 时，传上次已看的条数继续查",
                },
            },
            "required": ["start_date", "end_date"],
            "additionalProperties": False,
        },
        handler=search_events,
    )
