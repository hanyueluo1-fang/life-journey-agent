from datetime import date

import httpx
import pytest

from app.adapters.dataxapi import API_URL, DataXAPI, DataXAPIError
from app.article_sync import date_range, sync

ACCOUNT = "gh_example"
DAY = date(2026, 11, 22)
ARTICLE = "https://mp.weixin.qq.com/s?__biz=account&mid=100&idx=1&sn=example"
IMAGE = "https://mmbiz.qpic.cn/example/640?wx_fmt=jpeg"


def item(article_id, timestamp, url=ARTICLE):
    return {"id": article_id, "url": url, "published_at": timestamp, "author": {"id": ACCOUNT}}


def response(*, items=None, cursor=None, detail=None):
    data = {"items": items} if detail is None else {"item": detail}
    return httpx.Response(200, json={
        "code": "ok",
        "data": data,
        "meta": {"result_status": "complete"},
        "page": {"has_more": cursor is not None, "next_cursor": cursor},
    })


class MemoryCollect:
    def __init__(self):
        self.articles = {}

    def contains(self, article_id):
        return article_id in self.articles

    def save(self, article_id, article):
        self.articles[article_id] = article


def test_sync_resolves_account_filters_shanghai_dates_and_skips_existing():
    calls = []

    def respond(request):
        route = request.url.path
        calls.append(route)
        params = request.url.params
        assert request.headers["X-Max-Price"] == "0.02"
        if route.endswith("/search"):
            assert params["query"] == "测试账号"
            return response(items=[{"name": "测试账号", "id": ACCOUNT}])
        if route.endswith("/list"):
            assert params["id"] == ACCOUNT
            if not params.get("cursor"):
                return response(cursor="page2", items=[
                    item("later", "2026-11-22T16:00:00Z", "https://mp.weixin.qq.com/s/later"),
                ])
            assert params["cursor"] == "page2"
            return response(cursor="unneeded", items=[
                item("target", "2026-11-21T16:00:00Z", ARTICLE.replace("https:", "http:") + "&scene=1#rd"),
                item("older", "2026-11-21T15:59:59Z", "https://mp.weixin.qq.com/s/older"),
            ])
        assert route.endswith("/get")
        assert params["url"] == ARTICLE
        assert params["view"] == "full"
        return response(detail={
            "id": "target", "title": "示例图文", "text": "正文🙂",
            "ext": {"markdown": f"正文🙂\n\n![]({IMAGE})\n\n![]({IMAGE})"},
        })

    store = MemoryCollect()
    with httpx.Client(base_url=API_URL, transport=httpx.MockTransport(respond)) as client:
        api = DataXAPI(client)
        account_id = api.resolve_account("测试账号")
        assert sync(api, account_id, DAY, DAY, store)["saved"] == 1
        assert sync(api, account_id, DAY, DAY, store)["skipped"] == 1

    assert calls.count("/v1/wechat_mp/accounts/articles/list") == 4
    assert calls.count("/v1/wechat_mp/articles/get") == 1
    article, = store.articles.values()
    assert article.source_url == ARTICLE
    assert article.publish_time == "2026-11-22T00:00:00+08:00"
    assert article.body == "正文🙂"
    assert article.images == (IMAGE,)


def test_failed_detail_can_be_retried_without_redownloading_saved_articles():
    second_url = "https://mp.weixin.qq.com/s/second"
    broken = True
    calls = []

    def respond(request):
        if request.url.path.endswith("/list"):
            return response(items=[
                item("first", "2026-11-22T06:00:00Z"),
                item("second", "2026-11-22T05:00:00Z", second_url),
            ])
        url = request.url.params["url"]
        calls.append(url)
        if url == ARTICLE and broken:
            return response(detail={"id": "first", "title": "缺少 Markdown", "text": "正文"})
        return response(detail={
            "id": "first" if url == ARTICLE else "second", "title": "标题", "text": "正文",
            "ext": {"markdown": "正文"},
        })

    store = MemoryCollect()
    with httpx.Client(base_url=API_URL, transport=httpx.MockTransport(respond)) as client:
        api = DataXAPI(client)
        first = sync(api, ACCOUNT, DAY, DAY, store)
        assert (first["saved"], first["failed"]) == (1, 1)
        broken = False
        second = sync(api, ACCOUNT, DAY, DAY, store)
        assert (second["saved"], second["skipped"], second["failed"]) == (1, 1, 0)
    assert calls == [ARTICLE, second_url, ARTICLE]
    assert len(store.articles) == 2


def test_repeated_cursor_reports_failure_instead_of_empty_date():
    def respond(request):
        return response(items=[item("later", "2026-11-23T01:00:00Z")], cursor="repeated")

    with httpx.Client(base_url=API_URL, transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(DataXAPIError, match="重复的分页游标"):
            DataXAPI(client).list_articles(ACCOUNT, DAY, DAY)


def test_recent_mode_syncs_every_item_without_fetching_second_page():
    second_url = "https://mp.weixin.qq.com/s/second"
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/list"):
            assert request.url.params.get("cursor") is None
            return response(items=[
                item("first", "2026-11-22T06:00:00Z"),
                item("second", "2026-11-15T05:00:00Z", second_url),
            ], cursor="do-not-fetch")
        return response(detail={
            "id": "first" if request.url.params["url"] == ARTICLE else "second",
            "title": "标题", "text": "正文", "ext": {"markdown": "正文"},
        })

    store = MemoryCollect()
    with httpx.Client(base_url=API_URL, transport=httpx.MockTransport(respond)) as client:
        api = DataXAPI(client)
        assert sync(api, ACCOUNT, None, None, store)["saved"] == 2
    assert calls.count("/v1/wechat_mp/accounts/articles/list") == 1
    assert calls.count("/v1/wechat_mp/articles/get") == 2


def test_retry_reuses_idempotency_key(monkeypatch):
    monkeypatch.setattr("app.adapters.dataxapi.sleep", lambda seconds: None)
    keys = []

    def respond(request):
        keys.append(request.headers["Idempotency-Key"])
        if len(keys) == 1:
            raise httpx.ReadTimeout("timeout")
        return response(items=[])

    with httpx.Client(base_url=API_URL, transport=httpx.MockTransport(respond)) as client:
        assert DataXAPI(client).list_articles(ACCOUNT, DAY, DAY) == []
    assert len(keys) == 2 and keys[0] == keys[1]


def test_date_ranges_include_yesterday_and_use_previous_natural_week():
    tuesday = date(2026, 11, 24)
    assert date_range(None, None, "daily", tuesday) == (date(2026, 11, 23), tuesday)
    assert date_range(None, None, "weekly", tuesday) == (date(2026, 11, 16), DAY)
    assert date_range(None, None, "recent", tuesday) == (None, None)
    with pytest.raises(ValueError, match="不能同时"):
        date_range(DAY, DAY, "daily", tuesday)
