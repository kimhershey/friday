"""
@file test_settings.py
@description 설정(CMN-CFG-01)의 검증 규칙을 확인합니다.
@module shared.tests.test_settings
"""

import pytest
from pydantic import ValidationError

from shared.config.settings import (
    BackendEndpointSettings,
    DatabaseSettings,
    GpuSettings,
    LoggingSettings,
    WatchSettings,
    WebBackendLinkSettings,
)
from shared.domain.operating_mode import OperatingMode

_VALID_TOKEN = "t" * 43


def test_endpoint_defaults_to_loopback() -> None:
    settings = BackendEndpointSettings(_env_file=None)

    assert settings.host == "127.0.0.1"
    assert settings.http_base_url == "http://127.0.0.1:8000"
    assert settings.ws_base_url == "ws://127.0.0.1:8000"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.0.10", "example.com"])  # noqa: S104
def test_endpoint_rejects_non_loopback_host(host: str) -> None:
    with pytest.raises(ValidationError):
        BackendEndpointSettings(host=host, _env_file=None)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_endpoint_accepts_loopback_host(host: str) -> None:
    assert BackendEndpointSettings(host=host, _env_file=None).host == host


def test_endpoint_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRIDAY_BACKEND_PORT", "8123")

    assert BackendEndpointSettings(_env_file=None).port == 8123


def test_service_token_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FRIDAY_IF02_WEB_BACKEND_TOKEN", raising=False)

    with pytest.raises(ValidationError):
        WebBackendLinkSettings(_env_file=None)


def test_service_token_rejects_short_value() -> None:
    with pytest.raises(ValidationError):
        WebBackendLinkSettings(token="short", _env_file=None)


def test_service_token_is_not_shown_in_repr() -> None:
    settings = WebBackendLinkSettings(token=_VALID_TOKEN, _env_file=None)

    assert _VALID_TOKEN not in repr(settings)
    assert settings.token.get_secret_value() == _VALID_TOKEN


def test_database_url_keeps_password_out_of_text() -> None:
    settings = DatabaseSettings(password="p@ss/word-123", _env_file=None)

    assert "p@ss/word-123" not in str(settings.url)
    assert "p@ss/word-123" not in repr(settings)
    assert settings.url.password == "p@ss/word-123"
    assert settings.url.drivername == "postgresql+asyncpg"


def test_database_rejects_non_loopback_host() -> None:
    with pytest.raises(ValidationError):
        DatabaseSettings(host="10.0.0.5", password="x", _env_file=None)


def test_logging_level_is_normalized() -> None:
    assert LoggingSettings(level="debug", _env_file=None).level == "DEBUG"

    with pytest.raises(ValidationError):
        LoggingSettings(level="verbose", _env_file=None)


def test_watch_command_is_read_as_json_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRIDAY_WATCH_BACKEND_COMMAND", '["python", "-m", "backend.app"]')

    settings = WatchSettings(_env_file=None)

    assert settings.backend_command == ["python", "-m", "backend.app"]
    assert settings.web_command is None


def test_gpu_budget_leaves_room_for_the_speech_servers() -> None:
    settings = GpuSettings(
        total_memory_mb=32768,
        budget_normal_mb=28672,
        budget_yield_mb=9216,
        speech_reserved_mb=3072,
        _env_file=None,
    )

    # 자리의 모델이 쓸 수 있는 예산은 모드의 예산에서 음성 서버의 몫을 뺀 값입니다.
    assert settings.budget_for(OperatingMode.NORMAL) == 25600
    assert settings.budget_for(OperatingMode.YIELD) == 6144
    # 최소 모드는 GPU에 아무것도 올리지 않습니다.
    assert settings.budget_for(OperatingMode.MINIMAL) == 0


def test_gpu_budget_does_not_go_below_zero_or_above_the_whole() -> None:
    small = GpuSettings(
        total_memory_mb=8192,
        budget_normal_mb=28672,
        budget_yield_mb=2048,
        speech_reserved_mb=3072,
        _env_file=None,
    )

    assert small.budget_for(OperatingMode.NORMAL) == 8192 - 3072
    assert small.budget_for(OperatingMode.YIELD) == 0


def test_gpu_budget_is_whole_when_speech_runs_off_the_gpu() -> None:
    settings = GpuSettings(budget_normal_mb=28672, speech_reserved_mb=0, _env_file=None)

    assert settings.budget_for(OperatingMode.NORMAL) == 28672
