"""
@file test_registry.py
@description 실행 단위 등록부(SCH-WATCH-01)의 순서와 띄우는 조건을 확인합니다(PRE-05).
@module scheduler.tests.test_registry
"""

from pathlib import Path

import pytest

from scheduler.modes import OperatingMode
from scheduler.tests.fakes import build_scheduler_settings
from scheduler.watch.registry import ExecutionUnitSpec, ModeAction, UnitRegistry
from scheduler.watch.screen_tokens import new_screen_tokens
from scheduler.watch.units import build_default_registry
from shared.config.settings import (
    MIN_SERVICE_TOKEN_LENGTH,
    SCREEN_MAIN_TOKEN_VARIABLE,
    SCREEN_OVERLAY_TOKEN_VARIABLE,
    BackendEndpointSettings,
    ScreenAccessSettings,
    WatchSettings,
    WebEndpointSettings,
)


def _spec(unit_id: str, start_order: int) -> ExecutionUnitSpec:
    return ExecutionUnitSpec(
        unit_id=unit_id,
        name=unit_id.lower(),
        command=("run", unit_id),
        working_dir=Path(),
        start_order=start_order,
    )


def test_units_are_listed_in_start_order() -> None:
    registry = UnitRegistry()
    registry.register(_spec("EU-03", 30))
    registry.register(_spec("EU-02", 10))
    registry.register(_spec("EU-01", 20))

    assert [spec.unit_id for spec in registry.in_start_order()] == ["EU-02", "EU-01", "EU-03"]


def test_duplicate_unit_is_rejected() -> None:
    registry = UnitRegistry()
    registry.register(_spec("EU-02", 10))

    with pytest.raises(ValueError, match="이미 등록된"):
        registry.register(_spec("EU-02", 20))


def test_empty_command_is_rejected() -> None:
    with pytest.raises(ValueError, match="실행 방법"):
        ExecutionUnitSpec(
            unit_id="EU-99", name="empty", command=(), working_dir=Path(), start_order=1
        )


def test_should_run_follows_condition_and_mode() -> None:
    enabled = {"value": False}
    spec = ExecutionUnitSpec(
        unit_id="EU-14",
        name="optional",
        command=("run",),
        working_dir=Path(),
        start_order=40,
        is_enabled=lambda: enabled["value"],
        mode_actions={OperatingMode.MINIMAL: ModeAction.STOP},
    )

    # 꺼 둔 동안에는 어느 모드에서도 띄우지 않습니다.
    assert not spec.should_run(OperatingMode.NORMAL)

    enabled["value"] = True
    assert spec.should_run(OperatingMode.NORMAL)
    assert spec.should_run(OperatingMode.YIELD)
    assert not spec.should_run(OperatingMode.MINIMAL)


def test_default_registry_uses_settings() -> None:
    settings = build_scheduler_settings(
        watch=WatchSettings(web_command=["node", "server.js"], _env_file=None),
        web_endpoint=WebEndpointSettings(port=3100, _env_file=None),
        backend_endpoint=BackendEndpointSettings(port=8100, _env_file=None),
    )

    specs = {spec.name: spec for spec in build_default_registry(settings).in_start_order()}

    assert list(specs) == ["backend", "web", "agent"]
    assert specs["backend"].health_url == "http://127.0.0.1:8100/health/live"
    assert specs["backend"].command[-2:] == ("-m", "backend.app")
    assert specs["web"].command == ("node", "server.js")
    assert specs["web"].health_url == "http://127.0.0.1:3100/api/health/live"
    assert specs["web"].environment == {"NEXT_TELEMETRY_DISABLED": "1"}
    assert specs["agent"].health_url is None
    assert specs["agent"].command[-2:] == ("-m", "agent")


def test_screen_tokens_go_only_to_the_web_server_and_the_host_agent() -> None:
    settings = build_scheduler_settings(
        watch=WatchSettings(web_command=["node", "server.js"], _env_file=None)
    )
    tokens = new_screen_tokens()

    specs = {spec.name: spec for spec in build_default_registry(settings, tokens).in_start_order()}

    expected = {
        "FRIDAY_SCREEN_ACCESS_MAIN_TOKEN": tokens.main,
        "FRIDAY_SCREEN_ACCESS_OVERLAY_TOKEN": tokens.overlay,
    }
    assert specs["web"].environment == {"NEXT_TELEMETRY_DISABLED": "1", **expected}
    assert specs["agent"].environment == expected
    # 백엔드는 화면을 띄우지도 확인하지도 않으므로 받지 않습니다.
    assert specs["backend"].environment == {}


def test_new_screen_tokens_differ_and_stay_out_of_logs() -> None:
    first = new_screen_tokens()
    second = new_screen_tokens()

    assert first.main != first.overlay
    assert first.main != second.main
    assert len(first.main) >= MIN_SERVICE_TOKEN_LENGTH
    assert len(first.overlay) >= MIN_SERVICE_TOKEN_LENGTH
    # 글로 바꿔도 값이 보이지 않습니다.
    assert first.main not in repr(first)
    assert first.overlay not in repr(first)


def test_the_host_agent_reads_the_tokens_the_scheduler_gives() -> None:
    tokens = new_screen_tokens()

    settings = ScreenAccessSettings(
        main_token=tokens.environment()[SCREEN_MAIN_TOKEN_VARIABLE],
        overlay_token=tokens.environment()[SCREEN_OVERLAY_TOKEN_VARIABLE],
        _env_file=None,
    )

    assert settings.main_token is not None
    assert settings.main_token.get_secret_value() == tokens.main
    assert settings.overlay_token is not None
    assert settings.overlay_token.get_secret_value() == tokens.overlay
    assert ScreenAccessSettings.model_config["env_prefix"] == "FRIDAY_SCREEN_ACCESS_"
