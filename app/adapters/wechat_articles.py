import re
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from app.dates import SHANGHAI_TIMEZONE

MAX_HTML_BYTES = 8 * 1024 * 1024
_IDENTITY_PARAMS = ("__biz", "mid", "idx", "sn")
_BLOCKS = {"br", "div", "section", "p", "li", "blockquote", "tr", "h1", "h2", "h3", "h4"}
_CAPTURES = {"activity-name", "publish_time", "js_content"}
_PUBLISH_TIMESTAMP = re.compile(r"\bvar\s+ct\s*=\s*['\"]?(\d{10})(?!\d)")


@dataclass(frozen=True)
class WechatArticle:
    source_url: str
    title: str
    publish_time: str | None
    body: str
    images: tuple[str, ...]


def normalize_article_url(url: str) -> str:
    url = url.strip()
    message = "请输入从公众号文章页面复制的 https://mp.weixin.qq.com/s 原文链接。"
    try:
        parts = urlsplit(url)
    except ValueError:
        raise ValueError(message) from None
    if parts.scheme != "https" or parts.netloc.lower() != "mp.weixin.qq.com":
        raise ValueError(message)
    base = "https://mp.weixin.qq.com"
    if re.fullmatch(r"/s/[A-Za-z0-9_-]+", parts.path):
        return base + parts.path
    if parts.path in {"/s", "/s/"}:
        params = parse_qs(parts.query)
        if all(len(params.get(key, [])) == 1 for key in _IDENTITY_PARAMS):
            identity = {key: params[key][0] for key in _IDENTITY_PARAMS}
            return f"{base}/s?{urlencode(identity)}"
    raise ValueError(message)


class _ArticlePage(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text: dict[str, list[str]] = {name: [] for name in _CAPTURES}
        self.metadata: dict[str, str] = {}
        self.images: list[str] = []
        self.timestamp: str | None = None
        self.body_closed = False
        self._capture: str | None = None
        self._container = ""
        self._depth = 0
        self._ignored = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._ignored = tag
            return
        values = dict(attrs)
        if tag == "meta" and values.get("content"):
            name = values.get("property") or values.get("name") or ""
            self.metadata[name] = values["content"] or ""
        if self._capture is None:
            element_id = values.get("id")
            if element_id in _CAPTURES:
                self._capture, self._container, self._depth = element_id, tag, 1
            return
        if tag == self._container:
            self._depth += 1
        if self._capture == "js_content":
            if tag in _BLOCKS:
                self.text["js_content"].append("\n")
            if tag == "img":
                image = values.get("data-src") or values.get("src") or ""
                image = f"https:{image}" if image.startswith("//") else image
                if re.fullmatch(r"https://[^\s]+", image):
                    self.images.append(image)

    def handle_endtag(self, tag: str) -> None:
        if tag == self._ignored:
            self._ignored = ""
        if self._capture is None:
            return
        if self._capture == "js_content" and tag in _BLOCKS:
            self.text["js_content"].append("\n")
        if tag == self._container:
            self._depth -= 1
            if self._depth == 0:
                if self._capture == "js_content":
                    self.body_closed = True
                self._capture = None

    def handle_data(self, data: str) -> None:
        if self._ignored:
            if self._ignored == "script" and self._capture is None and self.timestamp is None:
                match = _PUBLISH_TIMESTAMP.search(data)
                if match:
                    self.timestamp = match[1]
        elif self._capture is not None:
            self.text[self._capture].append(data)


def _parse_publish_time(value: str) -> str | None:
    value = value.strip()
    try:
        if re.fullmatch(r"\d{10}", value):
            return datetime.fromtimestamp(int(value), SHANGHAI_TIMEZONE).isoformat()
        localized = re.fullmatch(
            r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日(?:\s*(\d{1,2}):(\d{2})(?::(\d{2}))?)?",
            value,
        )
        if localized:
            year, month, day, hour, minute, second = localized.groups()
            value = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
            if hour is not None:
                value += f"T{hour.zfill(2)}:{minute}:{second or '00'}"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value).isoformat()
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=SHANGHAI_TIMEZONE)
        return timestamp.astimezone(SHANGHAI_TIMEZONE).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def parse_article_html(source_url: str, html: str) -> WechatArticle:
    source_url = normalize_article_url(source_url)
    page = _ArticlePage()
    page.feed(html)
    page.close()
    title = " ".join((page.metadata.get("og:title") or "".join(page.text["activity-name"])).split())
    body = "\n".join(
        clean for line in "".join(page.text["js_content"]).splitlines()
        if (clean := " ".join(line.split()))
    )
    images = tuple(dict.fromkeys(page.images))
    if not title or not page.body_closed or not (body or images):
        raise ValueError("页面没有可识别的公众号正文，请确认它是已正常打开的原文页面。")

    publish_time = (
        _parse_publish_time(page.metadata.get("article:published_time", ""))
        or _parse_publish_time("".join(page.text["publish_time"]))
        or _parse_publish_time(page.timestamp or "")
    )
    return WechatArticle(source_url, title, publish_time, body, images)


def pull_article(client: httpx.Client, source_url: str) -> WechatArticle:
    source_url = normalize_article_url(source_url)
    try:
        with client.stream("GET", source_url, follow_redirects=False) as response:
            if response.is_redirect:
                raise ValueError("微信返回跳转或验证页，请用浏览器正常打开原文后保存 HTML 再导入。")
            if not response.is_success:
                raise ValueError(f"微信返回 HTTP {response.status_code}，请检查原文是否仍可访问。")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_HTML_BYTES:
                    raise ValueError("文章网页超过 8 MiB，无法拉取。")
    except httpx.TimeoutException:
        raise ValueError("连接微信或读取文章超时。") from None
    except httpx.HTTPError:
        raise ValueError("无法读取微信文章，请检查本机网络。") from None
    try:
        html = data.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("微信返回的文章网页无法按 UTF-8 读取。") from None
    return parse_article_html(source_url, html)
