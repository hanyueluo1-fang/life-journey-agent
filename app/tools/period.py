from collections.abc import Awaitable, Callable
from typing import Any

from app.tools.registry import ToolSpec


def recent_periods_tool(records: list[dict[str, Any]]) -> ToolSpec:
    async def get_recent_periods(limit: int) -> list[dict[str, Any]]:
        actual = sorted(
            (record for record in records if record["actual"] is True),
            key=lambda record: record["start_date"],
            reverse=True,
        )
        return [dict(record) for record in actual[:limit]]

    return recent_periods_spec(get_recent_periods)


def recent_periods_spec(
    handler: Callable[[int], Awaitable[list[dict[str, Any]]]],
) -> ToolSpec:
    return ToolSpec(
        name="get_recent_periods",
        label="查询最近若干次实际经期",
        description=(
            "按新到旧返回最近 limit 次实际经期（排除预测），含起止日期和来源 ID。"
            "limit 为查询次数：问最近一次用 1，最近两次用 2，最大 10。"
            "没有结束标记时该次 end_date 为 null。无开始记录时返回空数组。"
        ),
        parameters={
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 10}},
            "required": ["limit"],
            "additionalProperties": False,
        },
        handler=handler,
    )
