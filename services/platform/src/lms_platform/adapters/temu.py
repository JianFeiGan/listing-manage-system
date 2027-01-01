from __future__ import annotations

import hashlib
import time
from typing import Any
from urllib.parse import urlencode

from lms_platform.adapters.base import (
    OAuthToken,
    PlatformCapabilities,
    PlatformCredentials,
    PlatformError,
    ShopIdentity,
    epoch_to_datetime,
    request_json,
    require_str,
)

# 调研 §4.2 / §4.3：US 站点授权页与 Open API 网关（EU/Global host 需按店铺站点切换）
_AUTHORIZE_URL = "https://seller.temu.com/open-platform/client-manage/authorization"
_ROUTER_URL = "https://openapi-b-us.temu.com/openapi/router"

# 调研 §4.4：明确可重试的业务错误码（限流与系统异常）
_RETRYABLE_BIZ_CODES = {"4000004", "4000000", "7000000"}


def _md5_sign(params: dict[str, str], app_secret: str) -> str:
    # 调研 §4.2 / §5.1：key ASCII 升序拼 key+value，首尾拼 app_secret，MD5 大写
    unsigned = {k: v for k, v in params.items() if k != "sign"}
    plain = app_secret + "".join(k + unsigned[k] for k in sorted(unsigned)) + app_secret
    return hashlib.md5(plain.encode("utf-8")).hexdigest().upper()


def _check_biz_error(data: dict[str, Any]) -> None:
    """Temu HTTP 200 但业务失败时（success=false 或 errorCode 非成功码）抛 PlatformError。"""
    err_code_raw = data.get("errorCode")
    err_code = (
        str(err_code_raw)
        if err_code_raw is not None and not isinstance(err_code_raw, bool)
        else None
    )
    success = data.get("success")
    failed = success is False or (err_code is not None and err_code not in ("0", "1000000"))
    if failed:
        code = err_code or "TEMU_BIZ_ERROR"
        raise PlatformError(
            code=code,
            message=f"temu 平台业务错误（code={code}）",
            retryable=code in _RETRYABLE_BIZ_CODES,
            raw=data,
        )


class TemuAdapter:
    """Temu Open API OAuth（Callback Authorization）适配器。"""

    platform = "temu"

    def capabilities(self) -> PlatformCapabilities:
        # 裁定 M1-11 / 调研 §4.3：独立结算 API 未核实 settlements=False，其余 True
        return PlatformCapabilities(
            listing=True, orders=True, inventory=True, settlements=False, ads=True
        )

    def authorize_url(
        self, *, state: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> str:
        # 调研 §4.2：文档给出 US 例 appKey / redirect_uri / state；
        # EU/Global 授权 URL 变体未核实（§4.6）。
        query = urlencode(
            {
                "appKey": credentials.client_id,
                "redirect_uri": redirect_uri,
                "state": state,
            }
        )
        return f"{_AUTHORIZE_URL}?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        # 裁定 M1-10 / 调研 §4.2：bg.open.accesstoken.create，首次调用 access_token 等于 code
        params = {
            "type": "bg.open.accesstoken.create",
            "app_key": credentials.client_id,
            "code": code,
            "access_token": code,
            "data_type": "JSON",
            "timestamp": str(int(time.time())),
        }
        params["sign"] = _md5_sign(params, credentials.client_secret)
        data = await request_json(
            platform=self.platform,
            method="POST",
            url=_ROUTER_URL,
            json_body=params,
        )
        _check_biz_error(data)
        result = data.get("result")
        body = result if isinstance(result, dict) else data
        access_token = require_str(body, "accessToken", self.platform)
        scopes_raw = body.get("apiScopeList")
        scopes = tuple(str(s) for s in scopes_raw) if isinstance(scopes_raw, list) else ()
        return OAuthToken(
            access_token=access_token,
            refresh_token=None,
            expires_at=epoch_to_datetime(body.get("expiredTime")),
            scopes=scopes,
        )

    async def refresh_access_token(
        self, *, refresh_token: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        """Temu 无已核实的 refresh token 机制（依据调研文档 §4.2 / §5.1，裁定 M1-10）。"""
        raise PlatformError(
            code="UNSUPPORTED_REFRESH",
            message="Temu 不支持 refresh token，需重新授权",
            retryable=False,
        )

    async def fetch_shop(
        self,
        *,
        access_token: str,
        credentials: PlatformCredentials | None = None,
        external_id: str | None = None,
    ) -> ShopIdentity:
        # 调研 §4.3 / §4.6 #1：bg.open.accesstoken.info.get 仅接口名已核实，
        # 店铺名称/国家等响应字段未核实，故按裁定 8 抛 SHOP_INFO_UNVERIFIED；
        # 裁定 M1-16：签名同步扩参，credentials / external_id 忽略。
        raise PlatformError(
            code="SHOP_INFO_UNVERIFIED",
            message="该平台店铺信息接口未核实",
            retryable=False,
        )
