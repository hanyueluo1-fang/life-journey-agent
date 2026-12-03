import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from app import articles
from app.adapters.wechat_articles import normalize_article_url, parse_article_html, pull_article


URL = "https://mp.weixin.qq.com/s/demo-article"
ARTICLE_HTML = """
<meta property="og:title" content="周末 &amp; 骑行">
<em id="publish_time">2026年11月24日 8:30</em>
<div id="js_content">
  <div><p>11月19日，我和朋友骑行。</p><p>路上<br>休息了一次。</p></div>
  <img data-src="//mmbiz.qpic.cn/example" src="data:image/png;base64,...">
  <img src="https://mmbiz.qpic.cn/example">
  <script>console.log('这个脚本不属于正文');</script>
</div>
<footer>这里也不属于正文</footer>
"""


def test_parse_article_extracts_only_content_and_publication_time():
    result = parse_article_html(URL, ARTICLE_HTML)
    assert result.source_url == URL
    assert result.title == "周末 & 骑行"
    assert result.body == "11月19日，我和朋友骑行。\n路上\n休息了一次。"
    assert result.publish_time == "2026-11-24T08:30:00+08:00"
    assert result.images == ("https://mmbiz.qpic.cn/example",)


def test_parse_article_keeps_missing_publication_time_unknown():
    html = '<h1 id="activity-name">活动记录</h1><div id="js_content">11月19日发生。</div>'
    assert parse_article_html(URL, html).publish_time is None
    assert parse_article_html(URL, html + '<script>var ct = "1795480200";</script>').publish_time == (
        "2026-11-24T08:30:00+08:00"
    )


def test_normalize_removes_tracking_parameters():
    assert normalize_article_url(f"{URL}?scene=1#wechat_redirect") == URL
    assert normalize_article_url("https://mp.weixin.qq.com/s?idx=2&mid=123&scene=1&sn=abc&__biz=123%3D") == (
        "https://mp.weixin.qq.com/s?__biz=123%3D&mid=123&idx=2&sn=abc"
    )


@pytest.mark.parametrize("url", [
    "https://mp.weixin.qq.com.example.com/s/demo",
    "https://other.example@mp.weixin.qq.com/s/demo",
    "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha?target_url=demo",
])
def test_normalize_rejects_non_article_addresses(url):
    with pytest.raises(ValueError, match="原文链接"):
        normalize_article_url(url)


def test_pull_does_not_follow_verification_redirect():
    def respond(request):
        assert str(request.url) == URL
        return httpx.Response(302, headers={"Location": "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha"})

    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
        with pytest.raises(ValueError, match="验证页"):
            pull_article(client, URL)


def test_pull_handles_timeout():
    def respond(request):
        raise httpx.ReadTimeout("slow response", request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ValueError, match="超时"):
            pull_article(client, URL)


def test_cli_pull_saves_successful_links_once_and_reports_inaccessible_pages(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    links = tmp_path / "links.txt"
    links.write_text(f"{URL}\n{URL}?scene=1\nhttps://mp.weixin.qq.com/s/unavailable\n", encoding="utf-8-sig")
    monkeypatch.setattr("sys.argv", ["articles", "pull", "--link-file", str(links)])
    requests = []

    def respond(request):
        requests.append(str(request.url))
        return httpx.Response(200, text=ARTICLE_HTML if str(request.url) == URL else "<title>验证</title>")

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(articles.httpx, "Client", lambda **kwargs: client)
    assert articles.main() == 1
    output = capsys.readouterr()
    assert "新增或更新 1 篇文章 · 失败 1 条" in output.out
    assert "第 3 条拉取失败" in output.err
    assert "我和朋友骑行" not in output.out + output.err
    assert requests == [URL, "https://mp.weixin.qq.com/s/unavailable"]
    with closing(sqlite3.connect(tmp_path / "data/wechat_articles.sqlite3")) as connection:
        assert connection.execute("SELECT source_url FROM articles").fetchall() == [(URL,)]


def test_cli_import_is_idempotent_and_does_not_erase_known_date(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    page = tmp_path / "saved.html"
    page.write_text(ARTICLE_HTML, encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["articles", "import-html", URL, str(page)])
    assert articles.main() == 0

    updated = ARTICLE_HTML.replace("<em id=\"publish_time\">2026年11月24日 8:30</em>", "")
    page.write_text(updated.replace("路上", "返程"), encoding="utf-8")
    assert articles.main() == 0
    with closing(sqlite3.connect(tmp_path / "data/wechat_articles.sqlite3")) as connection:
        [(url, publish_time, body, images)] = connection.execute(
            "SELECT source_url, publish_time, body, images FROM articles"
        ).fetchall()
    assert url == URL
    assert publish_time == "2026-11-24T08:30:00+08:00"
    assert "返程" in body
    assert json.loads(images) == ["https://mmbiz.qpic.cn/example"]
