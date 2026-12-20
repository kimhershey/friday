"""
@file test_screen_tools.py
@description 화면 보기 도구(SVC-BLT-08)의 등급, 호스트 에이전트에 보내는 명령, 그림의 저장, 모델에 보이는 것과 결과의 글을 확인합니다(VI-01).
@module backend.tests.test_screen_tools

테스트가 호스트 에이전트와 시각 모델 노릇을 합니다. 실제 화면은 찍지 않습니다.
"""

import asyncio
import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.app.core.app import create_app
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.screen_service import ScreenService
from backend.app.services.slot_runtime_service import SlotEmptyError
from backend.app.tools.base import ToolContext, ToolError, ToolOutput
from backend.app.tools.screen_tools import LookAtScreenTool
from backend.tests.conftest import build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from harness.engines.errors import EngineResponseError, EngineUnavailableError
from harness.engines.profile import ImageInput, InputKind, ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.loop.screen_reader import ScreenReader
from harness.tests.support import make_profile
from shared.config.settings import ScreenSettings
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
    ScreenRect,
)
from shared.protocol.host_screen import COMMAND_SCREEN_CAPTURE, ScreenCaptureData, pack_image
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.VOICE,
    now=datetime(2026, 12, 3, 9, 0, tzinfo=UTC),
)
_PNG = b"\x89PNG\r\n\x1a\n" + b"screen-shot"
_SHOT = ScreenCaptureData(
    image=pack_image(_PNG),
    image_width=640,
    image_height=480,
    rect=ScreenRect(left=100, top=100, width=800, height=600),
    app_name="setup.exe",
    window_title="설치 - 오류",
    without_own_windows=True,
)


def _seeing_profile(long_side: int = 896) -> ModelProfile:
    return make_profile(
        inputs=(InputKind.TEXT, InputKind.IMAGE),
        image=ImageInput(tokens_per_image=256, recommended_long_side=long_side, max_images=2),
    )


class _Runtime:
    """자리의 실행 구성 가운데 화면 서비스가 보는 것만 가진 가짜."""

    def __init__(self, reader: ScreenReader) -> None:
        self.screen_reader = reader
        self.model_name = "시험 모델"


class _Slots:
    """정해 둔 실행 구성을 내주는 가짜 자리 서비스."""

    def __init__(self, engine: ScriptedEngine | None) -> None:
        self.engine = engine
        self.asked: list[str] = []
        self.failure: Exception | None = None

    async def get(self, slot: str) -> _Runtime:
        self.asked.append(slot)
        if self.failure is not None:
            raise self.failure
        if self.engine is None:
            raise SlotEmptyError(slot)
        reader = ScreenReader(engine=self.engine, prompt="화면을 읽습니다.", max_tokens=300)
        return _Runtime(reader)


class _Kit:
    """화면 서비스와 도구, 그리고 그것이 기대는 가짜들."""

    def __init__(
        self,
        control: HostControlService,
        root: Path,
        *scripts: Script,
        profile: ModelProfile | None = None,
        has_model: bool = True,
        settings: ScreenSettings | None = None,
    ) -> None:
        self.engine = ScriptedEngine(profile or _seeing_profile(), list(scripts))
        self.slots = _Slots(self.engine if has_model else None)
        self.storage = LocalFileStorage(root)
        self.service = ScreenService(
            host=control,
            storage=self.storage,
            slots=self.slots,  # type: ignore[arg-type]
            settings=settings or ScreenSettings(_env_file=None),
        )
        self.tool = LookAtScreenTool(screen=self.service)

    async def stored(self, index: int) -> bytes | None:
        key = StorageKey(kind="captures", name=f"screen/{index:04d}.png")
        if await self.storage.stat(key) is None:
            return None
        return await self.storage.read_bytes(key)


@pytest.fixture
def host() -> HostConnectionService:
    return HostConnectionService(heartbeat_seconds=30)


@pytest.fixture
def control(host: HostConnectionService) -> HostControlService:
    return HostControlService(host=host)


@pytest.fixture
async def agent(host: HostConnectionService) -> AsyncIterator[FakeAgentLink]:
    """명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    yield link
    link.disconnect()
    await serving


async def _look(
    kit: _Kit, agent: FakeAgentLink, arguments: dict[str, Any] | None = None
) -> tuple[dict[str, Any], ToolOutput]:
    """도구를 한 번 돌리고, 호스트 에이전트가 받은 요청과 도구가 낸 결과를 돌려줍니다."""
    running = asyncio.create_task(kit.tool.run(arguments or {}, _CONTEXT))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=_SHOT.model_dump(mode="json")),
        reply_to=request.id,
    )
    return request.payload, await running


# ── 등록 항목 ─────────────────────────────────────────────


def test_looking_is_free_and_its_result_counts_as_outside_content(
    control: HostControlService, tmp_path: Path
) -> None:
    spec = _Kit(control, tmp_path).tool.spec

    assert (spec.name, spec.base_grade, spec.group) == (
        "look_at_screen",
        PermissionGrade.READ,
        ToolGroup.SCREEN,
    )
    assert spec.location is ExecutionLocation.HOST_AGENT
    # 화면에 적힌 글은 밖에서 온 것일 수 있어, 읽은 뒤의 동작은 승인을 받게 됩니다.
    assert spec.reads_external
    assert not spec.unattended_allowed


def test_the_tool_is_registered_after_the_other_builtin_tools() -> None:
    registry = create_app(build_test_settings()).state.tool_registry

    names = [tool.spec.name for tool in registry.all()]

    assert names[-2] == "look_at_screen"
    assert names[0] == "get_current_time"


# ── 화면 보기 ─────────────────────────────────────────────


async def test_the_window_in_use_is_shot_and_shown_to_the_model(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, text_script("디스크 공간이 부족하다는 오류입니다."))

    payload, output = await _look(kit, agent, {"question": "이 오류 뭐야?"})

    assert payload["command"] == COMMAND_SCREEN_CAPTURE
    assert payload["arguments"] == {
        "target": "active_window",
        "max_long_side": 896,
        "with_elements": False,
        "max_elements": 60,
        "skip_own_windows": True,
    }
    assert payload["timeout_seconds"] == 15.0
    assert output.text == "[화면에서 읽은 내용: 설치 - 오류]\n디스크 공간이 부족하다는 오류입니다."
    assert output.summary == "설치 - 오류 창을 봄"
    assert not output.is_error

    # 그림은 Data Storage에 두고, 모델에는 저장 키와 데이터 주소로 넘깁니다.
    assert await kit.stored(0) == _PNG
    request = kit.engine.requests[0]
    key = "captures/screen/0000.png"
    assert request.image_urls == {
        key: "data:image/png;base64," + base64.b64encode(_PNG).decode("ascii")
    }
    assert request.messages[1].images[0].storage_key == key
    assert request.messages[1].plain_text == "[찍은 창] 설치 - 오류\n[질문] 이 오류 뭐야?"
    assert kit.slots.asked == ["chat_main"]


async def test_a_profile_without_a_size_uses_the_default(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, text_script("메모장입니다."), profile=_seeing_profile(0))

    payload, _output = await _look(kit, agent)

    assert payload["arguments"]["max_long_side"] == 1280


async def test_only_so_many_shots_are_kept(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    scripts = [text_script(f"{index}번째 화면") for index in range(3)]
    settings = ScreenSettings(capture_keep=2, _env_file=None)
    kit = _Kit(control, tmp_path, *scripts, settings=settings)

    for _ in range(3):
        await _look(kit, agent)

    keys = [next(iter(request.image_urls)) for request in kit.engine.requests]
    assert keys == [
        "captures/screen/0000.png",
        "captures/screen/0001.png",
        "captures/screen/0000.png",
    ]
    assert await kit.stored(2) is None


async def test_shots_are_not_kept_when_told_so(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    settings = ScreenSettings(capture_keep=0, _env_file=None)
    kit = _Kit(control, tmp_path, text_script("메모장입니다."), settings=settings)

    _payload, output = await _look(kit, agent)

    assert output.text.endswith("메모장입니다.")
    assert await kit.stored(0) is None


# ── 하지 못할 때 ──────────────────────────────────────────


async def test_a_model_that_cannot_see_is_told_before_shooting(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, profile=make_profile())

    with pytest.raises(ToolError, match=r"시험 모델\)은 그림을 받지 못해"):
        await kit.tool.run({}, _CONTEXT)

    # 볼 수 없는 모델이면 화면을 찍지 않습니다.
    assert agent.pending_kinds() == []


async def test_an_empty_slot_is_told(control: HostControlService, tmp_path: Path) -> None:
    kit = _Kit(control, tmp_path, has_model=False)

    with pytest.raises(ToolError, match="화면을 볼 모델이 꽂혀 있지 않습니다"):
        await kit.tool.run({}, _CONTEXT)


async def test_an_unreadable_assignment_is_told(
    control: HostControlService, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path)
    kit.slots.failure = ConnectionRefusedError("DB에 닿지 못했습니다")

    with pytest.raises(ToolError, match="모델의 배정을 읽지 못해"):
        await kit.tool.run({}, _CONTEXT)


async def test_no_agent_means_no_screen(control: HostControlService, tmp_path: Path) -> None:
    kit = _Kit(control, tmp_path, text_script("쓰이지 않는 답"))

    with pytest.raises(ToolError, match=r"화면을 찍지 못했습니다\. PC를 다루는 호스트 에이전트가"):
        await kit.tool.run({}, _CONTEXT)

    assert kit.engine.requests == []


async def test_a_failure_of_the_agent_is_passed_on(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, text_script("쓰이지 않는 답"))

    running = asyncio.create_task(kit.tool.run({}, _CONTEXT))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(
            ok=False, error_code=ControlErrorCode.FAILED, error_detail="찍을 창이 없습니다."
        ),
        reply_to=request.id,
    )

    with pytest.raises(ToolError, match=r"화면을 찍지 못했습니다\. 찍을 창이 없습니다\."):
        await running


async def test_a_model_that_does_not_answer_is_told(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, EngineUnavailableError("추론 서버에 접속하지 못했습니다"))

    with pytest.raises(ToolError, match="모델이 읽어 주지 못했습니다"):
        await _look(kit, agent)


async def test_an_engine_that_rejects_the_picture_points_to_the_projector(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, EngineResponseError("그림을 받지 못함", status_code=500))

    with pytest.raises(ToolError, match="'화면 읽기' 자리에 이 모델의 프로젝터"):
        await _look(kit, agent)


async def test_an_empty_answer_is_told(
    control: HostControlService, agent: FakeAgentLink, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, text_script("  "))

    with pytest.raises(ToolError, match="아무것도 답하지 않았습니다"):
        await _look(kit, agent)
