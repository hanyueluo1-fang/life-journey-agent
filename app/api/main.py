'''FastAPI 服务端骨架：应用工厂、健康检查、统一错误响应与请求日志。

端点与小程序云函数的映射：
- GET  /bootstrap  ↔ bootstrap（返回 {user, settings}）
- POST /records    ↔ saveRecord（请求体 {date, ...patch}，返回 {record}）
- POST /settings   ↔ saveSettings（请求体为设置补丁，返回 {settings}）
- GET  /records    ↔ getMonthData（查询参数 month=yyyy-mm，返回 {settings, records, monthKey}）
- POST /records/reset ↔ resetRecords（返回 {user, settings: null, records: []}）
- GET  /insights   ↔ getInsights（返回 {settings, records}，summary 由小程序本地计算）
- POST /login      ↔ login（请求体 {code}，返回 {token, openid, user}）
- POST /query      ↔ Agent 查询（请求体 {question}，返回 {answer, steps, elapsedMs}）
- POST /chat       ↔ 聊天（额度、用户 API Key 与调用日志）
- POST /admin      ↔ adminApi（请求体 {action, ...参数}，返回 {ok, data}）

openid 一律来自访问令牌，绝不从请求体或查询参数读取。
'''

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import time
from pathlib import Path
from time import monotonic
from typing import Any, Awaitable, Callable

import httpx
import uvicorn
from dotenv import load_dotenv
from fastapi import Body, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.adapters.mysql_pool import MySQLPool
from app.adapters.admin_repo import AdminRepo
from app.adapters.chat_repo import ChatRepo
from app.adapters.records_repo import RecordsRepo
from app.api.auth import ApiError, get_current_openid, load_token_secret, sign_token
from app.api.chat_service import chat, get_quota, supported_providers, validate_api_key
from app.api.query_service import run_query
from app.config import Settings

logger = logging.getLogger(__name__)

SERVICE_NAME = 'life-agent-api'
_DATE_PATTERN = re.compile(r'\d{4}-\d{2}-\d{2}')
_WX_CODE2SESSION_URL = 'https://api.weixin.qq.com/sns/jscode2session'
_WX_APPID_ENV_NAME = 'WX_APPID'
_WX_APPSECRET_ENV_NAME = 'WX_APPSECRET'
_WX_REQUEST_TIMEOUT_SECONDS = 10
_DOCS_ENV_NAME = 'API_ENABLE_DOCS'
_HOST_ENV_NAME = 'API_HOST'
_PORT_ENV_NAME = 'API_PORT'
_QUERY_TIMEOUT_SECONDS = 60
_ADMIN_KEY_ENV_NAME = 'ADMIN_KEY'
_ADMIN_ACTIONS = frozenset({'stats', 'listUsers', 'userDetail', 'wipeUser'})
_ADMIN_DEFAULT_PAGE_SIZE = 20
_QUESTION_MAX_CHARS = 500
_CHAT_HISTORY_LIMIT = 20
_CHAT_HISTORY_CONTENT_MAX_CHARS = 1000
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
QueryRunner = Callable[[str, str], Awaitable[dict[str, Any]]]


def _validated_chat_history(value: object) -> list[dict[str, str]] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ApiError(400, 'history 必须是数组。', 'INVALID_HISTORY')
    normalized: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ApiError(400, 'history 项必须是对象。', 'INVALID_HISTORY')
        role = item.get('role')
        content = item.get('content')
        if role not in ('user', 'assistant') or not isinstance(content, str):
            raise ApiError(400, 'history 的 role 只能为 user/assistant。', 'INVALID_HISTORY')
        normalized.append({'role': role, 'content': content})
    return [
        {
            'role': item['role'],
            'content': item['content'][:_CHAT_HISTORY_CONTENT_MAX_CHARS],
        }
        for item in normalized[-_CHAT_HISTORY_LIMIT:]
    ]


def create_app(
    repo: RecordsRepo | None = None,
    admin_repo: AdminRepo | None = None,
    health_probe: Callable[[], bool] | None = None,
    query_runner: QueryRunner | None = None,
) -> FastAPI:
    '''创建 FastAPI 应用；API_TOKEN_SECRET 缺失时在此启动即失败。'''
    token_secret = load_token_secret()
    pool = None
    if repo is None:
        pool = MySQLPool()
        repo = RecordsRepo(pool)
        if health_probe is None:
            health_probe = _pool_health_probe(pool)
    if query_runner is None:
        query_pool = pool if pool is not None else MySQLPool()

        async def default_query_runner(openid: str, question: str) -> dict[str, Any]:
            return await run_query(openid, question, connection_source=query_pool)

        query_runner = default_query_runner
    if admin_repo is None:
        admin_repo = AdminRepo(pool if pool is not None else MySQLPool())
    chat_pool = pool if pool is not None else MySQLPool()
    chat_repo = ChatRepo(chat_pool)

    # 调试文档默认关闭，仅在 API_ENABLE_DOCS=1 时开启
    docs_enabled = os.getenv(_DOCS_ENV_NAME) == '1'
    app = FastAPI(
        title=SERVICE_NAME,
        docs_url='/docs' if docs_enabled else None,
        redoc_url='/redoc' if docs_enabled else None,
        openapi_url='/openapi.json' if docs_enabled else None,
    )
    app.state.token_secret = token_secret
    app.state.repo = repo
    app.state.admin_repo = admin_repo
    app.state.chat_pool = chat_pool
    app.state.chat_repo = chat_repo
    app.state.health_probe = health_probe

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, error: ApiError) -> JSONResponse:
        content = {'error': error.message}
        if error.code is not None:
            content['code'] = error.code
        return JSONResponse(status_code=error.status_code, content=content)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={'error': '请求参数无效。'})

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        logger.exception('未处理的异常：%s %s', request.method, request.url.path)
        return JSONResponse(status_code=500, content={'error': '服务器内部错误。'})

    @app.middleware('http')
    async def log_requests(request: Request, call_next: Callable) -> Any:
        '''请求日志：只记录方法、路径、状态与耗时，不记录请求体和 openid。'''
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000
        logger.info(
            '%s %s -> %d（%.1fms）',
            request.method, request.url.path, response.status_code, elapsed_ms,
        )
        return response

    @app.get('/health')
    def health() -> dict[str, Any]:
        try:
            mysql_ok = bool(app.state.health_probe())
        except Exception:
            logger.warning('MySQL 健康检查失败。', exc_info=True)
            mysql_ok = False
        return {'service': SERVICE_NAME, 'mysql': mysql_ok}

    @app.post('/login')
    def login(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        '''用微信登录 code 换 openid 并签发访问令牌；openid 只来自微信响应。'''
        code = payload.get('code')
        if not isinstance(code, str) or not code.strip():
            raise ApiError(400, '缺少微信登录 code。')
        # 配置缺失不影响启动，只在调用登录时报错
        appid = os.getenv(_WX_APPID_ENV_NAME, '').strip()
        appsecret = os.getenv(_WX_APPSECRET_ENV_NAME, '').strip()
        if not appid or not appsecret:
            raise ApiError(500, '服务端缺少微信登录配置。')
        session = _request_wx_session(appid, appsecret, code)
        openid = session.get('openid')
        if not isinstance(openid, str) or not openid:
            logger.warning('微信登录响应缺少 openid。')
            raise ApiError(502, '微信登录服务暂时不可用，请稍后重试。')
        user = repo.get_or_create_user(openid)
        token = sign_token(openid, secret=app.state.token_secret)
        logger.info('微信登录成功。')
        return {'token': token, 'openid': openid, 'user': user}

    @app.get('/bootstrap')
    def bootstrap(openid: str = Depends(get_current_openid)) -> dict[str, Any]:
        try:
            return repo.bootstrap(openid)
        except ValueError as error:
            raise ApiError(400, str(error)) from None

    @app.post('/records')
    def save_record(
        payload: dict[str, Any] = Body(default={}),
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        day = payload.get('date')
        if not isinstance(day, str) or not _DATE_PATTERN.fullmatch(day):
            raise ApiError(400, '无效的记录日期：应为 yyyy-mm-dd。')
        # 与云函数一致：未知字段由 RecordsRepo 白名单忽略，这里只剥离 date
        patch = {name: value for name, value in payload.items() if name != 'date'}
        try:
            return repo.upsert_record(openid, day, patch)
        except ValueError as error:
            raise ApiError(400, str(error)) from None

    @app.post('/settings')
    def save_settings(
        payload: dict[str, Any] = Body(default={}),
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        try:
            return repo.upsert_settings(openid, payload)
        except ValueError as error:
            raise ApiError(400, str(error)) from None

    @app.get('/records')
    def get_records(
        month: str | None = Query(default=None),
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        # 与 getMonthData 云函数一致：month 缺省或非法时由 repo 回退为当前上海月份
        try:
            return repo.get_month(openid, month)
        except ValueError as error:
            raise ApiError(400, str(error)) from None

    @app.post('/records/reset')
    def reset_records(
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        try:
            return repo.reset_records(openid)
        except ValueError as error:
            raise ApiError(400, str(error)) from None

    @app.get('/insights')
    def get_insights(
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        # 与 getInsights 云函数一致但不返回 summary：小程序端用本地 buildInsightsSummary 计算
        try:
            return repo.get_all_records(openid)
        except ValueError as error:
            raise ApiError(400, str(error)) from None

    @app.post('/query')
    async def query(
        payload: dict[str, Any] = Body(default={}),
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        question = payload.get('question')
        if not isinstance(question, str) or not question.strip():
            raise ApiError(400, '问题不能为空。')
        started = monotonic()
        try:
            result = await asyncio.wait_for(
                query_runner(openid, question), timeout=_QUERY_TIMEOUT_SECONDS
            )
        except TimeoutError:
            raise ApiError(504, '查询超时，请稍后重试。') from None
        except Exception as error:
            logger.warning('查询失败：%s。', type(error).__name__)
            raise ApiError(502, '查询服务暂时不可用，请稍后重试。') from None
        elapsed_ms = int((monotonic() - started) * 1000)
        return {
            'answer': result.get('answer'),
            'steps': result.get('steps'),
            'elapsedMs': elapsed_ms,
        }

    @app.post('/chat')
    async def chat_endpoint(
        payload: dict[str, Any] = Body(default={}),
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        question = payload.get('question')
        if (
            not isinstance(question, str)
            or not question.strip()
            or len(question) > _QUESTION_MAX_CHARS
        ):
            raise ApiError(400, '问题必须是非空字符串且不超过 500 字。', 'INVALID_QUESTION')
        history = _validated_chat_history(payload.get('history'))
        return await chat(
            openid,
            question,
            pool=app.state.chat_pool,
            settings=Settings.from_env(),
            history=history,
        )

    @app.get('/chat/quota')
    async def chat_quota(openid: str = Depends(get_current_openid)) -> dict[str, Any]:
        return await get_quota(
            openid, pool=app.state.chat_pool, settings=Settings.from_env()
        )

    @app.post('/chat/key')
    async def save_chat_key(
        payload: dict[str, Any] = Body(default={}),
        openid: str = Depends(get_current_openid),
    ) -> dict[str, Any]:
        provider = payload.get('provider')
        if not isinstance(provider, str) or provider not in supported_providers():
            raise ApiError(400, '不支持的 API Key 提供方。', 'INVALID_PROVIDER')
        api_key = payload.get('apiKey')
        if not isinstance(api_key, str) or not api_key.strip():
            raise ApiError(400, 'API Key 不能为空。', 'INVALID_API_KEY')
        api_key = api_key.strip()
        if not os.getenv('CHAT_KEY_SECRET', '').strip():
            raise ApiError(
                503, '服务端未配置加密密钥，暂时无法保存 API Key。', 'CHAT_DISABLED'
            )
        await validate_api_key(provider, api_key, settings=Settings.from_env())
        try:
            app.state.chat_repo.save_key(openid, provider, api_key)
        except ValueError as error:
            raise ApiError(400, str(error), 'INVALID_API_KEY') from None
        return {'ok': True, 'quotaMode': 'ownkey'}

    @app.delete('/chat/key')
    def delete_chat_key(openid: str = Depends(get_current_openid)) -> dict[str, Any]:
        app.state.chat_repo.delete_key(openid)
        return {'ok': True, 'quotaMode': 'quota'}

    @app.post('/admin')
    def admin(
        payload: dict[str, Any] = Body(default={}),
        x_admin_key: str | None = Header(default=None, alias='x-admin-key'),
    ) -> dict[str, Any]:
        '''迁移 adminApi 云函数；口令只在请求头中传输。'''
        expected_key = os.getenv(_ADMIN_KEY_ENV_NAME, '').strip()
        if not expected_key:
            raise ApiError(503, '管理口令未配置')
        if not _admin_key_matches(x_admin_key, expected_key):
            raise ApiError(401, '管理口令无效')

        action = payload.get('action')
        if action not in _ADMIN_ACTIONS:
            raise ApiError(400, f'unknown action: {action}')
        if action in {'userDetail', 'wipeUser'}:
            openid = payload.get('openid')
            if not isinstance(openid, str) or not openid.strip():
                raise ApiError(400, '缺少 openid。')
            try:
                if action == 'userDetail':
                    data = admin_repo.user_detail(openid)
                else:
                    data = admin_repo.wipe_user(openid)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            return {'ok': True, 'data': data}

        try:
            if action == 'stats':
                data = admin_repo.stats()
            else:
                data = admin_repo.list_users(
                    _admin_page_size(payload), _admin_offset(payload)
                )
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        return {'ok': True, 'data': data}

    return app


def _request_wx_session(appid: str, appsecret: str, code: str) -> dict[str, Any]:
    '''调用微信 code2session；日志只记录 errcode，绝不记录 code/secret/session_key。'''
    try:
        response = httpx.get(
            _WX_CODE2SESSION_URL,
            params={
                'appid': appid,
                'secret': appsecret,
                'js_code': code,
                'grant_type': 'authorization_code',
            },
            timeout=_WX_REQUEST_TIMEOUT_SECONDS,
        )
        data = response.json()
    except (httpx.HTTPError, ValueError) as error:
        # 异常文本可能带有含密钥的请求 URL，只记录异常类型名
        logger.warning('微信登录请求失败：%s。', type(error).__name__)
        raise ApiError(502, '微信登录服务暂时不可用，请稍后重试。') from None
    if response.status_code != 200 or not isinstance(data, dict):
        logger.warning('微信登录响应异常：HTTP %d。', response.status_code)
        raise ApiError(502, '微信登录服务暂时不可用，请稍后重试。')
    errcode = data.get('errcode', 0)
    if not errcode:
        return data
    logger.warning('微信登录失败：errcode=%s。', errcode)
    if errcode in (40029, 40163):
        raise ApiError(401, '登录凭证已失效，请重新登录。')
    if errcode in (40125, 40013):
        raise ApiError(500, '微信登录配置有误，请联系管理员。')
    raise ApiError(502, '微信登录服务暂时不可用，请稍后重试。')


def _pool_health_probe(pool: MySQLPool) -> Callable[[], bool]:
    def probe() -> bool:
        with pool.borrow() as connection:
            connection.ping(reconnect=False)
        return True

    return probe


def _admin_key_matches(provided: str | None, expected: str) -> bool:
    return hmac.compare_digest(provided or '', expected)


def _admin_page_size(payload: dict[str, Any]) -> int:
    value = payload.get('limit', payload.get('pageSize', _ADMIN_DEFAULT_PAGE_SIZE))
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('listUsers limit 必须是整数。')
    if not 1 <= value <= 100:
        raise ValueError('listUsers limit 必须在 1 到 100 之间。')
    return value


def _admin_offset(payload: dict[str, Any]) -> int:
    value = payload.get('offset', payload.get('skip', 0))
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('listUsers offset 必须是整数。')
    if value < 0:
        raise ValueError('listUsers offset 不能为负。')
    return value


def main() -> None:
    '''脚本入口：先加载项目根 .env，再按 API_HOST/API_PORT 启动服务。'''
    logging.basicConfig(level=logging.INFO)
    load_dotenv(_PROJECT_ROOT / '.env')
    host = os.getenv(_HOST_ENV_NAME, '127.0.0.1')
    port = int(os.getenv(_PORT_ENV_NAME, '8000'))
    uvicorn.run(create_app(), host=host, port=port)


if __name__ == '__main__':
    main()
