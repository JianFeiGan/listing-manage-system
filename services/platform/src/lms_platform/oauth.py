from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from lms_shared.errors import AppError, ConflictError, NotFoundError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_platform import service
from lms_platform.adapters import (
    OAuthToken,
    PlatformAdapter,
    PlatformCredentials,
    PlatformError,
    get_adapter,
)
from lms_platform.crypto import TokenCipher, get_cipher
from lms_platform.models import Authorization
from lms_platform.settings import PlatformSettings


class UpstreamError(AppError):
    code = "UPSTREAM_ERROR"
    status_code = 502


def _settings() -> PlatformSettings:
    return PlatformSettings()  # type: ignore[call-arg]


def _redirect_uri_for(platform: str, settings: PlatformSettings) -> str:
    """eBay 优先使用 EBAY_OAUTH_REDIRECT_URI（RuName），未设/空串回退 OAUTH_REDIRECT_URI。"""
    if platform == "ebay":
        return settings.ebay_oauth_redirect_uri or settings.oauth_redirect_uri
    return settings.oauth_redirect_uri


def _verify_state(state: str, *, tenant_id: UUID, shop_id: UUID) -> None:
    """校验 state 签名、有效期及 shop_id / tenant_id 匹配，失败统一抛 409。"""
    settings = _settings()
    try:
        payload = jwt.decode(
            state, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError as exc:
        raise ConflictError("授权 state 无效或已过期") from exc
    if (
        payload.get("shop_id") != str(shop_id)
        or payload.get("tenant_id") != str(tenant_id)
    ):
        raise ConflictError("授权 state 无效或已过期")


async def _adapter_and_credentials(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID
) -> tuple[PlatformAdapter, PlatformCredentials]:
    """按店铺所属平台账号定位平台与凭据并解密（店铺或凭据不存在均抛 404）。"""
    shop = await service.get_shop(session, tenant_id=tenant_id, shop_id=shop_id)
    account = await service.get_platform_account(
        session, tenant_id=tenant_id, account_id=shop.platform_account_id
    )
    credential = await service.get_credential_by_platform(
        session, tenant_id=tenant_id, platform=account.platform
    )
    if credential is None:
        raise NotFoundError("平台凭据未配置")
    cipher = get_cipher()
    credentials = PlatformCredentials(
        client_id=cipher.decrypt(credential.client_id_enc),
        client_secret=cipher.decrypt(credential.client_secret_enc),
    )
    return get_adapter(account.platform), credentials


async def build_authorize_url(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID
) -> tuple[str, str]:
    """生成平台授权跳转 URL 与签名 state（10 分钟有效）。"""
    adapter, credentials = await _adapter_and_credentials(
        session, tenant_id=tenant_id, shop_id=shop_id
    )
    settings = _settings()
    now = datetime.now(UTC)
    state = jwt.encode(
        {
            "shop_id": str(shop_id),
            "tenant_id": str(tenant_id),
            "nonce": uuid4().hex,
            "iat": now,
            "exp": now + timedelta(minutes=10),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    url = adapter.authorize_url(
        state=state,
        redirect_uri=_redirect_uri_for(adapter.platform, settings),
        credentials=credentials,
    )
    return url, state


def _apply_token(auth: Authorization, token: OAuthToken, cipher: TokenCipher) -> None:
    auth.access_token_enc = cipher.encrypt(token.access_token)
    # 平台 refresh 未返回新 refresh_token 时保留原 refresh_token（如 eBay）
    if token.refresh_token is not None:
        auth.refresh_token_enc = cipher.encrypt(token.refresh_token)
    auth.expires_at = token.expires_at
    auth.status = "active"
    auth.last_error = None


async def complete_authorization(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID, code: str, state: str
) -> Authorization:
    """用授权码换取 token 并加密落库；同一 shop 已存在授权记录则更新。"""
    _verify_state(state, tenant_id=tenant_id, shop_id=shop_id)
    adapter, credentials = await _adapter_and_credentials(
        session, tenant_id=tenant_id, shop_id=shop_id
    )
    settings = _settings()
    try:
        token = await adapter.exchange_code(
            code=code,
            redirect_uri=_redirect_uri_for(adapter.platform, settings),
            credentials=credentials,
        )
    except PlatformError as exc:
        # 裁定 M1-16：换 token 失败显形为 502，不泄露平台原始响应；尚未首次 commit，回滚会话
        await session.rollback()
        raise UpstreamError("平台授权码换取 token 失败") from exc

    cipher = get_cipher()
    auth = await service.get_authorization(
        session, tenant_id=tenant_id, shop_id=shop_id
    )
    if auth is None:
        auth = Authorization(
            tenant_id=tenant_id, shop_id=shop_id, access_token_enc=""
        )
        session.add(auth)
    _apply_token(auth, token, cipher)
    try:
        await session.commit()
    except IntegrityError as exc:
        # 并发首次授权命中 uq_authorization_tenant_shop：回滚并转 409
        await session.rollback()
        raise ConflictError("店铺授权已存在或并发更新冲突") from exc
    return auth


async def _do_refresh(
    session: AsyncSession, *, auth: Authorization, tenant_id: UUID, shop_id: UUID
) -> Authorization:
    """强制用 refresh_token 刷新；失败置 invalid 并抛 502 UpstreamError（不泄露平台响应）。"""
    cipher = get_cipher()
    try:
        if not auth.refresh_token_enc:
            raise PlatformError(
                code="NO_REFRESH_TOKEN",
                message="缺少 refresh_token，无法刷新",
                retryable=False,
            )
        adapter, credentials = await _adapter_and_credentials(
            session, tenant_id=tenant_id, shop_id=shop_id
        )
        refresh_token = cipher.decrypt(auth.refresh_token_enc)
        token = await adapter.refresh_access_token(
            refresh_token=refresh_token, credentials=credentials
        )
    except PlatformError as exc:
        auth.status = "invalid"
        auth.last_error = str(exc)[:500]
        await session.commit()
        raise UpstreamError("平台授权刷新失败") from exc

    _apply_token(auth, token, cipher)
    await session.commit()
    return auth


async def get_valid_access_token(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID
) -> str:
    """获取有效 access_token：剩余有效期不足 skew 时自动刷新。"""
    auth = await service.get_authorization(
        session, tenant_id=tenant_id, shop_id=shop_id
    )
    if auth is None or auth.status != "active":
        raise ConflictError("店铺未授权或授权已失效")

    settings = _settings()
    now = datetime.now(UTC)
    expires_at = auth.expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at is None or expires_at - now > timedelta(
        seconds=settings.token_refresh_skew_seconds
    ):
        return get_cipher().decrypt(auth.access_token_enc)

    refreshed = await _do_refresh(
        session, auth=auth, tenant_id=tenant_id, shop_id=shop_id
    )
    return get_cipher().decrypt(refreshed.access_token_enc)


async def refresh_authorization(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID
) -> Authorization:
    """强制刷新店铺授权 token（跨租户/店铺不存在 404；无授权记录 409）。"""
    await service.get_shop(session, tenant_id=tenant_id, shop_id=shop_id)
    auth = await service.get_authorization(
        session, tenant_id=tenant_id, shop_id=shop_id
    )
    if auth is None:
        raise ConflictError("店铺未授权或授权已失效")
    return await _do_refresh(
        session, auth=auth, tenant_id=tenant_id, shop_id=shop_id
    )
