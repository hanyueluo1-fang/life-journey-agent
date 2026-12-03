'''API 访问令牌：HMAC-SHA256 签名的轻量 token 方案。

令牌格式为 base64url(payload).base64url(签名)，payload 是 {"openid", "exp"}。
密钥只从环境变量 API_TOKEN_SECRET 读取，缺失时启动即失败。
'''

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import Header, Request

TOKEN_TTL_SECONDS = 30 * 24 * 60 * 60  # 有效期 30 天
SECRET_ENV_NAME = 'API_TOKEN_SECRET'


class ApiError(Exception):
    '''统一 JSON 错误响应 {"error": ...} 的载体。'''

    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.code = code


class TokenError(ValueError):
    '''访问令牌校验失败。'''


class TokenInvalidError(TokenError):
    '''令牌格式错误或签名不匹配。'''


class TokenExpiredError(TokenError):
    '''令牌已超过有效期。'''


def load_token_secret() -> str:
    '''从环境变量读取签名密钥；缺失时直接失败，不使用任何默认值。'''
    secret = os.getenv(SECRET_ENV_NAME, '').strip()
    if not secret:
        raise RuntimeError(
            f'请设置 {SECRET_ENV_NAME} 环境变量后再启动 API 服务'
            '（可用 python -c "import secrets; print(secrets.token_urlsafe(32))" 生成）。'
        )
    return secret


def sign_token(
    openid: str, *, secret: str | None = None, now: float | None = None
) -> str:
    '''为 openid 签发有效期 30 天的访问令牌。'''
    issued = time.time() if now is None else now
    payload = {'openid': openid, 'exp': int(issued + TOKEN_TTL_SECONDS)}
    body = _b64encode(json.dumps(payload, separators=(',', ':')).encode('utf-8'))
    return f'{body}.{_b64encode(_signature(body, _resolve_secret(secret)))}'


def verify_token(
    token: str, *, secret: str | None = None, now: float | None = None
) -> str:
    '''校验令牌并返回 openid；失败时抛出 TokenError 的子类。'''
    if not isinstance(token, str) or token.count('.') != 1:
        raise TokenInvalidError('访问令牌格式无效。')
    body, signature = token.split('.')
    expected = _b64encode(_signature(body, _resolve_secret(secret)))
    if not hmac.compare_digest(signature, expected):
        raise TokenInvalidError('访问令牌签名无效。')
    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, UnicodeDecodeError):
        raise TokenInvalidError('访问令牌内容无效。') from None
    if not isinstance(payload, dict):
        raise TokenInvalidError('访问令牌内容无效。')
    openid = payload.get('openid')
    expires_at = payload.get('exp')
    if not isinstance(openid, str) or not openid:
        raise TokenInvalidError('访问令牌内容无效。')
    if not isinstance(expires_at, (int, float)):
        raise TokenInvalidError('访问令牌内容无效。')
    current = time.time() if now is None else now
    if current >= expires_at:
        raise TokenExpiredError('访问令牌已过期。')
    return openid


def get_current_openid(
    request: Request, authorization: str | None = Header(default=None)
) -> str:
    '''FastAPI 依赖：从 Authorization: Bearer <token> 解析 openid。'''
    if not authorization or not authorization.startswith('Bearer '):
        raise ApiError(401, '缺少访问令牌，请先登录。')
    token = authorization.removeprefix('Bearer ').strip()
    if not token:
        raise ApiError(401, '缺少访问令牌，请先登录。')
    try:
        return verify_token(token, secret=request.app.state.token_secret)
    except TokenExpiredError:
        raise ApiError(401, '登录已过期，请重新登录。') from None
    except TokenError:
        raise ApiError(401, '访问令牌无效。') from None


def _resolve_secret(secret: str | None) -> str:
    return secret if secret else load_token_secret()


def _signature(body: str, secret: str) -> bytes:
    return hmac.new(secret.encode('utf-8'), body.encode('ascii'), hashlib.sha256).digest()


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _b64decode(text: str) -> bytes:
    padding = '=' * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)
