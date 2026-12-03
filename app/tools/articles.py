from collections.abc import Awaitable, Callable
from typing import Any

from app.tools.exercise import DATE_SCHEMA
from app.tools.registry import ToolInputError, ToolSpec


def search_articles_spec(
    handler: Callable[..., Awaitable[dict[str, Any]]],
) -> ToolSpec:
    async def search_articles(
        keyword: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        if (start_date is None) != (end_date is None):
            raise ToolInputError("start_date 和 end_date 需同时提供。")
        if start_date is not None and start_date > end_date:
            raise ToolInputError("start_date 不得晚于 end_date。")
        return await handler(
            keyword=keyword, start_date=start_date, end_date=end_date, offset=offset
        )

    return ToolSpec(
        name="search_articles",
        label="检索已归档的公众号文章",
        description=(
            "检索本人已归档的公众号文章，按发表时间新到旧返回，一次最多 20 条摘要。"
            "keyword 同时匹配标题和正文；start_date、end_date 限定发表日期（含起止两日，格式 YYYY-MM-DD）。"
            "条件都提供时取交集；都不提供时返回最近 10 篇。"
            "返回 items、total、truncated；items 中每条结果含 source_id、标题、发表日期、原文链接和正文开头摘录。"
            "total 是条件命中总数，truncated 表示当前页被截断；total 超过返回条数时可用 offset 翻页。"
            "需要全文时用 get_article，只需要正文图片链接时用 get_article_images。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "minLength": 1},
                "start_date": DATE_SCHEMA,
                "end_date": DATE_SCHEMA,
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "翻页用：上次返回 truncated=true 时，传上次已看的条数继续查",
                },
            },
            "additionalProperties": False,
        },
        handler=search_articles,
    )


def get_article_spec(
    handler: Callable[[str], Awaitable[dict[str, Any] | None]],
) -> ToolSpec:
    return ToolSpec(
        name="get_article",
        label="读取一篇公众号文章全文",
        description=(
            "按 search_articles 返回的 source_id 读取单篇文章，"
            "返回标题、发表日期、原文链接、完整正文和正文图片链接数组。文章不存在时返回 null。"
        ),
        parameters={
            "type": "object",
            "properties": {"source_id": {"type": "string", "minLength": 1}},
            "required": ["source_id"],
            "additionalProperties": False,
        },
        handler=handler,
    )


def get_article_images_spec(
    handler: Callable[[str], Awaitable[dict[str, Any] | None]],
) -> ToolSpec:
    async def get_article_images(source_id: str) -> dict[str, Any] | None:
        article = await handler(source_id)
        if article is None:
            return None
        images = article.get("images", [])
        return {"images": images[:9]}

    return ToolSpec(
        name="get_article_images",
        label="读取一篇公众号文章的正文图片链接",
        description=(
            "按 search_articles 返回的 source_id 读取单篇文章的正文图片链接，"
            "返回按原文顺序排列的 images 数组，最多 9 条。文章不存在时返回 null。"
        ),
        parameters={
            "type": "object",
            "properties": {"source_id": {"type": "string", "minLength": 1}},
            "required": ["source_id"],
            "additionalProperties": False,
        },
        handler=get_article_images,
    )
