"""
@file units.py
@description 프로세스 감시(SCH-WATCH-01) — 1단계에서 감시하는 실행 단위를 등록합니다.
@module scheduler.watch.units

추론 서버(EU-06~08)는 GPU 관리자(SCH-GPU)가 띄우므로 해당 구현 단계에서 등록합니다.
2단계의 웹캠 손짓 인식기(EU-14)도 같은 방식으로 한 건을 더하면 됩니다.
"""

import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from scheduler.settings import SchedulerSettings
from scheduler.watch.registry import ExecutionUnitSpec, UnitRegistry
from scheduler.watch.screen_tokens import ScreenTokens
from shared.config.paths import PROJECT_ROOT

WEB_DIR = PROJECT_ROOT / "web"
_NEXT_BIN = "node_modules/next/dist/bin/next"


# 이 PC 밖으로 사용 통계를 보내지 않게 합니다(온프레미스).
_WEB_ENVIRONMENT = {"NEXT_TELEMETRY_DISABLED": "1"}


class UnitCommandError(RuntimeError):
    """실행 단위의 실행 방법을 정하지 못했을 때의 오류."""


def _default_web_command(host: str, port: int, configured_node: Path | None) -> tuple[str, ...]:
    """
    웹 서버의 기본 실행 방법. 셸이나 npm을 거치지 않고 node로 직접 띄워,
    멈출 때 자식 프로세스가 남지 않게 합니다.

    @param host: 웹 서버가 들을 주소
    @param port: 웹 서버가 들을 포트
    @param configured_node: 설정에서 정한 Node.js의 위치(함께 설치된 것 포함). 없으면 PATH에서 찾습니다.
    """
    node_path = str(configured_node) if configured_node is not None else shutil.which("node")
    if node_path is None:
        raise UnitCommandError(
            "node를 찾지 못했습니다. Node.js를 설치하거나 실행 방법을 지정하세요."
        )
    return (node_path, _NEXT_BIN, "start", "--hostname", host, "--port", str(port))


def _python_module_command(module: str) -> tuple[str, ...]:
    """지금 실행 중인 Python으로 모듈을 띄우는 실행 방법."""
    return (sys.executable, "-m", module)


def _choose(override: Sequence[str] | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if override:
        return tuple(override)
    return default


def build_default_registry(
    settings: SchedulerSettings, screen_tokens: ScreenTokens | None = None
) -> UnitRegistry:
    """
    1단계의 실행 단위 등록부를 만듭니다. 백엔드, 웹 서버, 호스트 에이전트 순으로 띄웁니다.

    @param settings: 작업 실행기 설정
    @param screen_tokens: 웹 서버와 호스트 에이전트에 줄 화면 토큰. 없으면 주지 않습니다.
    @returns: 실행 단위 등록부
    @raises UnitCommandError: 기본 실행 방법을 정하지 못했을 때
    """
    registry = UnitRegistry()
    # 화면 토큰은 확인하는 웹 서버와 창을 여는 호스트 에이전트만 받습니다.
    screen_environment = {} if screen_tokens is None else screen_tokens.environment()
    watch = settings.watch
    web = settings.web_endpoint
    backend = settings.backend_endpoint

    # EU-02 백엔드. 웹과 호스트 에이전트가 기대므로 가장 먼저 띄웁니다.
    registry.register(
        ExecutionUnitSpec(
            unit_id="EU-02",
            name="backend",
            command=_choose(watch.backend_command, _python_module_command("backend.app")),
            working_dir=PROJECT_ROOT,
            start_order=10,
            health_url=f"{backend.http_base_url}/health/live",
        )
    )

    # EU-01 웹 서버.
    web_command = watch.web_command or _default_web_command(web.host, web.port, watch.node_path)
    registry.register(
        ExecutionUnitSpec(
            unit_id="EU-01",
            name="web",
            command=tuple(web_command),
            working_dir=WEB_DIR,
            start_order=20,
            health_url=f"{web.http_base_url}/api/health/live",
            environment={**_WEB_ENVIRONMENT, **screen_environment},
        )
    )

    # EU-03 호스트 에이전트. 포트를 열지 않으므로 프로세스가 살아 있는지만 봅니다.
    registry.register(
        ExecutionUnitSpec(
            unit_id="EU-03",
            name="agent",
            command=_choose(watch.agent_command, _python_module_command("agent")),
            working_dir=PROJECT_ROOT,
            start_order=30,
            environment=screen_environment,
        )
    )
    return registry
