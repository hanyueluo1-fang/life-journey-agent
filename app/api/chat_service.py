'''聊天接口业务层：限流、额度、用户 Key 与调用日志。'''

from __future__ import annotations

import asyncio
import re
from collections import deque
from datetime import datetime
from threading import Lock
from time import monotonic
from typing import Any
from urllib.parse import urlparse

import httpx

from app.adapters.chat_repo import ChatRepo
from app.adapters.mysql_pool import ConnectionSource
from app.agent.llm_client import LLMClient
from app.api.auth import ApiError
from app.api.query_service import run_query
from app.config import Settings
from app.dates import SHANGHAI_TIMEZONE


# 新用户默认额度；已有用户以 chat_quota.limit_ 为准。
_CHAT_LIMIT = 5
_RATE_LIMIT = 10
_RATE_WINDOW_SECONDS = 60
_MODEL_TIMEOUT_SECONDS = 60
_KEY_VALIDATION_TIMEOUT_SECONDS = 10
_URL_PATTERN = re.compile(r'https?://\S+', re.IGNORECASE)
_IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
_URL_BOUNDARY_CHARS = ',.;:!?)]}>"\''
_IMAGE_LIMIT = 9
_ORPHANED_ORDERED_LIST = re.compile(r'\d+\s*[.)、](?:\s*\d+\s*[.)、])*')
_PROVIDERS = {
    'deepseek': ('https://api.deepseek.com/v1', 'deepseek-chat'),
    'kimi': ('https://api.kimi.com/coding/v1', 'kimi-for-coding'),
    'glm': ('https://open.bigmodel.cn/api/paas/v4', 'glm-4.6'),
}
_RATE_LOCK = Lock()
_RATE_CALLS: dict[str, deque[float]] = {}


def _token_count(value: Any) -> int:
    '''把上游 token 数归一化为非负整数；未采集到时写 0。'''
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


async def chat(
    openid: str,
    question: str,
    *,
    pool: ConnectionSource,
    settings: Settings,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    '''执行一次聊天请求；quota 模式先扣额度，模型失败再退款。'''
    _consume_rate_limit(openid)
    repo = ChatRepo(pool)
    account_type = 'admin' if openid in settings.admin_openids else 'normal'
    key = repo.get_key(openid)
    quota_mode = 'ownkey' if key is not None else 'quota'

    if key is not None:
        provider = key['provider']
        if provider not in _PROVIDERS:
            raise ApiError(400, '不支持的 API Key 提供方。', 'INVALID_PROVIDER')
        user_base_url, user_model = _PROVIDERS[provider]
        user_api_key = key['apiKey']

    consumed = account_type == 'normal' and quota_mode == 'quota'
    period = datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m')
    if consumed and not repo.try_consume(openid, period, _CHAT_LIMIT):
        raise ApiError(429, '本月额度已用完，请配置自己的 API Key 继续使用。', 'QUOTA_EXCEEDED')

    try:
        if key is None:
            result = await asyncio.wait_for(
                run_query(
                    openid,
                    question,
                    connection_source=pool,
                    llm_override=None,
                    history=history,
                ),
                timeout=_MODEL_TIMEOUT_SECONDS,
            )
        else:
            async with httpx.AsyncClient() as model_http:
                llm_override = LLMClient(
                    model_http,
                    base_url=user_base_url,
                    model=user_model,
                    api_key=user_api_key,
                    timeout_seconds=settings.model_timeout_seconds,
                    temperature=None if provider == 'kimi' else settings.llm_temperature,
                    top_p=None if provider == 'kimi' else settings.llm_top_p,
                )
                result = await asyncio.wait_for(
                    run_query(
                        openid,
                        question,
                        connection_source=pool,
                        llm_override=llm_override,
                        history=history,
                    ),
                    timeout=_MODEL_TIMEOUT_SECONDS,
                )
    except (TimeoutError, RuntimeError, ValueError, httpx.HTTPError) as error:
        if consumed:
            repo.refund(openid, period)
        raise _model_error(error) from None

    raw_answer = str(result.get('answer', ''))
    answer, images = _extract_images(raw_answer)
    source = str(result.get('source', 'chat'))
    repo.log_call(
        openid,
        question,
        answer,
        source,
        account_type,
        _token_count(result.get('tokens')),
    )
    return {
        'answer': answer,
        'images': images,
        'source': source,
        'steps': result.get('steps'),
        'elapsedMs': result.get('elapsedMs', 0),
        'accountType': account_type,
        'quota': _quota(repo, openid, period, account_type, quota_mode),
    }


async def get_quota(
    openid: str, *, pool: ConnectionSource, settings: Settings
) -> dict[str, Any]:
    '''返回账户类型与额度模式；openid 只来自调用方token。'''
    repo = ChatRepo(pool)
    account_type = 'admin' if openid in settings.admin_openids else 'normal'
    quota_mode = 'ownkey' if repo.get_key(openid) is not None else 'quota'
    period = datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m')
    return {
        'accountType': account_type,
        'quota': _quota(repo, openid, period, account_type, quota_mode),
    }


def supported_providers() -> frozenset[str]:
    return frozenset(_PROVIDERS)


async def validate_api_key(
    provider: str,
    api_key: str,
    *,
    settings: Settings,
) -> None:
    '''保存前真实调用一次 provider，只按 HTTP 状态码判断 Key 是否可用。'''
    if not api_key.isascii():
        raise ApiError(400, '这个 API Key 无效，请检查后再保存。', 'INVALID_API_KEY')
    base_url, model = _PROVIDERS[provider]
    payload: dict[str, Any] = {
        'model': model,
        'messages': [{'role': 'user', 'content': 'ping'}],
        'max_tokens': 16,
    }
    if provider != 'kimi':
        payload['temperature'] = settings.llm_temperature
        payload['top_p'] = settings.llm_top_p

    try:
        async with httpx.AsyncClient(timeout=_KEY_VALIDATION_TIMEOUT_SECONDS) as client:
            response = await client.post(
                f'{base_url}/chat/completions',
                json=payload,
                headers={'Authorization': f'Bearer {api_key}'},
            )
    except httpx.HTTPError:
        raise ApiError(
            502, '服务商暂时无法验证这个 Key，请稍后重试。', 'KEY_VALIDATION_FAILED'
        ) from None

    if response.status_code == 200:
        return
    if response.status_code in (401, 403):
        raise ApiError(400, '这个 API Key 无效，请检查后再保存。', 'INVALID_API_KEY')
    raise ApiError(
        502, '服务商暂时无法验证这个 Key，请稍后重试。', 'KEY_VALIDATION_FAILED'
    )


def _remove_image_only_list_lines(answer: str, image_urls: list[str]) -> str:
    kept_lines = []
    for line in answer.splitlines():
        if any(url in line for url in image_urls):
            line_without_urls = line
            for url in image_urls:
                line_without_urls = line_without_urls.replace(url, '')
            if _ORPHANED_ORDERED_LIST.fullmatch(line_without_urls.strip()):
                continue
        kept_lines.append(line)
    return '\n'.join(kept_lines)


def _extract_images(answer: str) -> tuple[str, list[str]]:
    all_image_urls: list[str] = []
    for candidate in _URL_PATTERN.findall(answer):
        url = _trim_url_boundary(candidate)
        parsed_url = urlparse(url)
        host = (parsed_url.hostname or '').lower()
        path = parsed_url.path.lower()
        is_image = (
            host == 'mmbiz.qpic.cn'
            or host.endswith('.mmbiz.qpic.cn')
            or path.endswith(_IMAGE_EXTENSIONS)
        )
        if is_image and url not in all_image_urls:
            all_image_urls.append(url)

    images = all_image_urls[:_IMAGE_LIMIT]
    cleaned_answer = _remove_image_only_list_lines(answer, all_image_urls)
    for url in all_image_urls:
        cleaned_answer = re.sub(
            rf'[ \t]*{re.escape(url)}[ \t]*',
            '',
            cleaned_answer,
        )
    cleaned_answer = re.sub(r'!\[[^\]]*\]\(\s*\)', '', cleaned_answer)
    cleaned_answer = re.sub(r'[ \t]{2,}', ' ', cleaned_answer)
    cleaned_answer = re.sub(r'\n{3,}', '\n\n', cleaned_answer)
    return cleaned_answer.strip(), images


def _trim_url_boundary(candidate: str) -> str:
    url = candidate
    while url and (url[-1] in _URL_BOUNDARY_CHARS or ord(url[-1]) > 127):
        url = url[:-1]
    return url


def _quota(
    repo: ChatRepo,
    openid: str,
    period: str,
    account_type: str,
    quota_mode: str,
) -> dict[str, Any]:
    if account_type == 'admin':
        status = {'used': 0, 'limit': 0, 'remaining': 0}
    else:
        status = repo.quota_status(openid, period)
    return {**status, 'quotaMode': quota_mode}


def _consume_rate_limit(openid: str) -> None:
    now = monotonic()
    with _RATE_LOCK:
        for owner, calls in list(_RATE_CALLS.items()):
            while calls and now - calls[0] >= _RATE_WINDOW_SECONDS:
                calls.popleft()
            if not calls:
                del _RATE_CALLS[owner]
        calls = _RATE_CALLS.setdefault(openid, deque())
        if len(calls) >= _RATE_LIMIT:
            if not calls:
                del _RATE_CALLS[openid]
            raise ApiError(429, '请求太频繁，请稍后再试。', 'RATE_LIMITED')
        calls.append(now)


def _model_error(error: Exception) -> ApiError:
    status = str(getattr(error, 'code', error))
    if status == 'model_auth_error':
        return ApiError(400, '你的 API Key 无效，请重新配置。', 'INVALID_API_KEY')
    if isinstance(error, TimeoutError) or status == 'model_timeout':
        return ApiError(504, '模型请求超时，请稍后重试。', 'MODEL_TIMEOUT')
    return ApiError(502, '模型服务暂时不可用，请稍后重试。', 'LLM_UNAVAILABLE')
