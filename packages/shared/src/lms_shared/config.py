from typing import Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str
    redis_url: str
    rabbitmq_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 7
    internal_api_token: str | None = None

    @field_validator("internal_api_token", mode="before")
    @classmethod
    def _blank_internal_api_token_as_none(cls, value: Any) -> Any:
        """空串/纯空白视同未配置，避免空值令牌被当成有效密钥。"""
        if isinstance(value, str) and not value.strip():
            return None
        return value
