from pydantic_settings import BaseSettings, SettingsConfigDict


class GatewaySettings(BaseSettings):
    """网关独立配置：不强制要求数据库与 MQ 连接串。"""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    identity_url: str = "http://localhost:8001"
    product_url: str = "http://localhost:8002"
    platform_url: str = "http://localhost:8003"
    supply_url: str = "http://localhost:8004"
    rate_limit_per_minute: int = 100
    redis_url: str = "redis://localhost:6379/0"


def get_settings() -> GatewaySettings:
    # 每次请求重新读取环境变量，避免测试覆盖环境变量后被缓存污染
    return GatewaySettings()  # type: ignore[call-arg]
