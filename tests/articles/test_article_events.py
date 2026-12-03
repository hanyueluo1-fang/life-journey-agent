import json
from datetime import date

import httpx
import pytest

from app.adapters.mysql_events import ArticleEvent, EventSource
from app.agent.llm_client import LLMClient
from app.article_events import extract, index_pending, validate_events
from app.event_taxonomy import TAGS

SOURCE = EventSource("article", date(2026, 11, 23), "昨晚跟朋友打麻将。明天还想打。", "hash")
EVENT = {"event_date": "2026-11-22", "event_text": "跟朋友打麻将", "evidence": "昨晚跟朋友打麻将"}


def test_event_validation_keeps_evidence_and_folds_exact_duplicates():
    events = validate_events(SOURCE, {"events": [EVENT, EVENT]})
    assert events == (ArticleEvent(date(2026, 11, 22), EVENT["event_text"], EVENT["evidence"]),)


def test_event_validation_extracts_legal_tags_in_order():
    events = validate_events(SOURCE, {"events": [{
        **EVENT, "tags": ["社交娱乐", "出行", "社交娱乐", "购物", 3],
    }]})
    assert events == (
        ArticleEvent(
            date(2026, 11, 22), EVENT["event_text"], EVENT["evidence"], ("社交娱乐", "出行")
        ),
    )


@pytest.mark.parametrize("tags", ["社交娱乐", {"tag": "出行"}, ["购物"], [3], None])
def test_illegal_tags_do_not_discard_the_event(tags):
    events = validate_events(SOURCE, {"events": [{**EVENT, "tags": tags}]})
    assert events == (
        ArticleEvent(date(2026, 11, 22), EVENT["event_text"], EVENT["evidence"], ()),
    )


def test_event_validation_still_rejects_unknown_fields():
    with pytest.raises(ValueError):
        validate_events(SOURCE, {"events": [{**EVENT, "summary": "多余字段"}]})


@pytest.mark.parametrize("update", [
    {"event_date": "2026-11-24"},
    {"event_date": "20261122"},
    {"evidence": "正文里没有的引文"},
])
def test_event_validation_rejects_future_dates_and_hallucinated_evidence(update):
    with pytest.raises(ValueError):
        validate_events(SOURCE, {"events": [{**EVENT, **update}]})


def model_response(events):
    return httpx.Response(200, json={"choices": [{
        "finish_reason": "tool_calls",
        "message": {"role": "assistant", "tool_calls": [{
            "id": "generated", "type": "function",
            "function": {"name": "record_events", "arguments": json.dumps({"events": events})},
        }]},
    }]})


@pytest.mark.asyncio
async def test_extractor_passes_publish_date_and_body_without_storage_identifiers():
    def respond(request):
        payload = json.loads(request.content)
        assert json.loads(payload["messages"][-1]["content"]) == {
            "published_date": "2026-11-23", "body": SOURCE.body,
        }
        assert payload["tools"][0]["function"]["name"] == "record_events"
        item_schema = payload["tools"][0]["function"]["parameters"]["properties"]["events"]["items"]
        assert item_schema["properties"]["tags"]["items"]["enum"] == list(TAGS)
        return model_response([EVENT])

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        model = LLMClient(http, base_url="https://example.test/v1", model="mock", api_key="test")
        events = await extract(model, SOURCE)
    assert events[0].date == date(2026, 11, 22)


@pytest.mark.asyncio
async def test_pending_index_can_store_empty_results_and_leaves_failed_articles_for_retry():
    second = EventSource("second", date(2026, 11, 23), "明天还想打。", "second-hash")

    class Store:
        def __init__(self):
            self.saved = {}

        def pending(self):
            return [source for source in (SOURCE, second) if source.article_id not in self.saved]

        def replace(self, source, events):
            self.saved[source.article_id] = events
            return True

    fail = True

    def respond(request):
        body = json.loads(json.loads(request.content)["messages"][-1]["content"])["body"]
        if body == SOURCE.body:
            return httpx.Response(503) if fail else model_response([EVENT])
        return model_response([])

    store = Store()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        model = LLMClient(http, base_url="https://example.test/v1", model="mock", api_key="test")
        assert await index_pending(store, model) == {"matched": 2, "indexed": 1, "events": 0, "failed": 1}
        fail = False
        assert await index_pending(store, model) == {"matched": 1, "indexed": 1, "events": 1, "failed": 0}
        assert await index_pending(store, model) == {"matched": 0, "indexed": 0, "events": 0, "failed": 0}
