import json
from importlib.resources import files

from app.adapters.article_store import ArticleStore
from app.adapters.mysql_pool import ConnectionSource
from app.tools.articles import get_article_images_spec, get_article_spec, search_articles_spec
from app.tools.exercise import exercise_tool, latest_exercise_tool
from app.tools.period import recent_periods_tool
from app.tools.registry import ToolRegistry


class _NoArticleConnectionSource:
    def borrow(self):
        raise RuntimeError("Mock registry has no article database")

    def close(self) -> None:
        pass


def build_mock_registry(
    connection_source: ConnectionSource | None = None,
) -> ToolRegistry:
    """Mock period/exercise data; articles use the supplied MySQL connection source."""
    history = json.loads(
        files("app.tools").joinpath("mock_history.json").read_text(encoding="utf-8")
    )
    store = ArticleStore(connection_source or _NoArticleConnectionSource())
    registry = ToolRegistry()
    registry.register(recent_periods_tool(history["periods"]))
    registry.register(exercise_tool(history["exercises"]))
    registry.register(latest_exercise_tool(history["exercises"]))
    registry.register(search_articles_spec(store.search))
    registry.register(get_article_spec(store.get))
    registry.register(get_article_images_spec(store.get))
    return registry
