from lms_shared.config import BaseServiceSettings


class PlatformSettings(BaseServiceSettings):
    """平台账号服务配置。"""

    credential_encryption_key: str
    oauth_redirect_uri: str = "http://localhost/api/v1/oauth/callback"
    token_refresh_skew_seconds: int = 300
