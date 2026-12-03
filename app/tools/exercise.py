from collections.abc import Awaitable, Callable
from typing import Any

from app.dates import today_in_shanghai
from app.tools.registry import ToolInputError, ToolResultEnvelope, ToolSpec

DATE_SCHEMA = {"type": "string", "format": "date", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}


def exercise_tool(records: list[dict[str, Any]]) -> ToolSpec:
    async def get_exercises(start_date: str, end_date: str) -> dict[str, Any]:
        return exercise_response([
            dict(record)
            for record in sorted(records, key=lambda item: item["date"])
            if start_date <= record["date"] <= end_date
        ])

    return exercise_spec(get_exercises)


def latest_exercise_tool(records: list[dict[str, Any]]) -> ToolSpec:
    async def get_latest_exercise() -> dict[str, Any] | None:
        today = today_in_shanghai().isoformat()
        latest = max((record["date"] for record in records if record["date"] <= today), default=None)
        if latest is None:
            return None
        return {
            "date": latest,
            "records": [dict(record) for record in records if record["date"] == latest],
        }

    return latest_exercise_spec(get_latest_exercise)


def latest_exercise_spec(handler: Callable[[], Awaitable[dict[str, Any] | None]]) -> ToolSpec:
    return ToolSpec(
        name="get_latest_exercise",
        label="查询最新运动日",
        description=(
            "查询最近一次运动记录。按日期查找截至今天最新的运动记录日，返回该日的全部运动及来源。"
            "适用于未指定日期范围的最近一次运动查询。同日记录没有具体时间可判断先后。"
            "无运动记录时返回 null。"
        ),
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handler,
    )


def exercise_summary(data: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "count": len(data),
        "total_minutes": sum(record.get("minutes") or 0 for record in data),
    }


def exercise_response(data: list[dict[str, Any]]) -> ToolResultEnvelope:
    return ToolResultEnvelope(data=data, summary=exercise_summary(data))


def exercise_spec(
    handler: Callable[[str, str], Awaitable[dict[str, Any] | list[dict[str, Any]]]],
) -> ToolSpec:
    async def get_exercises(start_date: str, end_date: str) -> dict[str, Any]:
        if start_date > end_date:
            raise ToolInputError("start_date 不得晚于 end_date。")
        result = await handler(start_date, end_date)
        if isinstance(result, list):
            return exercise_response(result)
        return result

    return ToolSpec(
        name="get_exercises",
        label="查询指定日期范围的运动",
        description=(
            "按日期查询运动记录，含起止两日。日期格式为 YYYY-MM-DD。"
            "返回日期、类型、时长（分钟）和来源 ID。适用时返回距离（公里，未记录时为 null）。"
            "旅行按天记录，使用 days，minutes 为 null。"
            "空数组表示该区间没有运动记录。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "start_date": DATE_SCHEMA,
                "end_date": DATE_SCHEMA,
            },
            "required": ["start_date", "end_date"],
            "additionalProperties": False,
        },
        handler=get_exercises,
    )
