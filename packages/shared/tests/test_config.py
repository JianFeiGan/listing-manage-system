import pytest
from lms_shared.config import BaseServiceSettings
from pydantic import ValidationError


def test_settings_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    s = BaseServiceSettings()  # type: ignore[call-arg]
    assert s.jwt_algorithm == "HS256"
    assert s.access_token_ttl_minutes == 30
    assert s.refresh_token_ttl_days == 7
    assert s.env == "dev"


def test_settings_requires_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError):
        BaseServiceSettings()  # type: ignore[call-arg]
