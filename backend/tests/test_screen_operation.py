"""
@file test_screen_operation.py
@description 화면 조작(SVC-BLT-08, PC-06)의 되풀이와 도구를 확인합니다 — 화면을 찍고, 모델이 고른 동작을 호스트 에이전트에 보내고, 안 되면 멈춥니다.
@module backend.tests.test_screen_operation

테스트가 호스트 에이전트와 시각 모델 노릇을 합니다. 실제 화면과 입력은 건드리지 않습니다.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.app.core.app import create_app
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.screen_operation_service import (
    ScreenOperation,
    ScreenOperationService,
    StopKind,
    is_ad,
)
from backend.app.services.screen_service import ScreenError, ScreenService
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.screen_tools import OperateScreenTool, stopped_answer
from backend.tests.conftest import build_test_settings
from backend.tests.tool_fakes import tool_call_script
from backend.tests.voice_fakes import FakeAgentLink
from harness.engines.errors import EngineResponseError, EngineUnavailableError
from harness.engines.profile import ImageInput, InputKind, ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.loop.screen_operator import ScreenOperator
from harness.tests.support import make_profile
from shared.config.settings import ScreenSettings
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_APPS_FOCUS,
    KIND_CONTROL_RESULT,
    AppActionData,
    AppActionStatus,
    ControlErrorCode,
    ControlResult,
    ScreenRect,
)
from shared.protocol.host_input import COMMAND_INPUT_ACT, InputActData
from shared.protocol.host_screen import (
    COMMAND_SCREEN_CAPTURE,
    ElementKind,
    ScreenCaptureData,
    ScreenElement,
    pack_image,
)
from shared.storage.local_file_storage import LocalFileStorage

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.VOICE,
    now=datetime(2026, 12, 3, 9, 0, tzinfo=UTC),
)
_WINDOW = ScreenRect(left=100, top=200, width=800, height=600)
_SAVE = ScreenElement(
    number=1,
    kind=ElementKind.BUTTON,
    name="저장",
    rect=ScreenRect(left=300, top=400, width=80, height=30),
)
_GRAYED = ScreenElement(
    number=2,
    kind=ElementKind.BUTTON,
    name="되돌리기",
    rect=ScreenRect(left=400, top=400, width=80, height=30),
    is_enabled=False,
)
_NAME_BOX = ScreenElement(
    number=3,
    kind=ElementKind.INPUT,
    name="파일 이름",
    rect=ScreenRect(left=300, top=300, width=200, height=24),
)


def _shot(app_name: str = "Notepad.exe", title: str = "제목 없음 - 메모장") -> ScreenCaptureData:
    """메모장 창을 찍은 화면. 그림은 창의 절반 크기입니다."""
    return ScreenCaptureData(
        image=pack_image(b"\x89PNG\r\n\x1a\n" + b"shot"),
        image_width=400,
        image_height=300,
        rect=_WINDOW,
        app_name=app_name,
        window_title=title,
        elements=[_SAVE, _GRAYED, _NAME_BOX],
        without_own_windows=True,
    )


def _act(name: str, **arguments: object) -> Script:
    return tool_call_script(name, json.dumps(arguments))


def _profile(*, can_see: bool = True) -> ModelProfile:
    if not can_see:
        return make_profile()
    return make_profile(
        inputs=(InputKind.TEXT, InputKind.IMAGE),
        image=ImageInput(tokens_per_image=256, recommended_long_side=896, max_images=2),
    )


class _Runtime:
    """자리의 실행 구성 가운데 화면 조작이 보는 것만 가진 가짜."""

    def __init__(self, operator: ScreenOperator) -> None:
        self.screen_operator = operator
        self.model_name = "시험 모델"


class _Slots:
    """정해 둔 실행 구성을 내주는 가짜 자리 서비스."""

    def __init__(self, engine: ScriptedEngine) -> None:
        self.engine = engine

    async def get(self, slot: str) -> _Runtime:
        operator = ScreenOperator(
            engine=self.engine, prompt="화면을 조작합니다.", max_tokens=400, recent_steps=5
        )
        return _Runtime(operator)


class _Host:
    """화면을 찍어 주고 입력을 받아 적는 호스트 에이전트 노릇."""

    def __init__(self, link: FakeAgentLink) -> None:
        self.link = link
        # 찍으라는 명령에 차례로 돌려줄 화면. 다 쓰면 마지막 것을 되풀이합니다.
        self.shots: list[ScreenCaptureData] = [_shot()]
        self.captures: list[dict[str, Any]] = []
        self.inputs: list[dict[str, Any]] = []
        # 앞으로 가져오라는 명령과, 그 명령에 돌려줄 결과.
        self.focuses: list[str] = []
        self.focus_status = AppActionStatus.DONE
        # 명령을 받은 차례(찍기, 앞으로 가져오기, 입력).
        self.order: list[str] = []
        # 입력 명령을 하지 못했다고 답하게 합니다.
        self.refusal: str | None = None
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._serve())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)

    async def _serve(self) -> None:
        while True:
            request = await self.link.receive()
            payload = request.payload
            self.order.append(payload["command"])
            if payload["command"] == COMMAND_APPS_FOCUS:
                name = payload["arguments"]["name"]
                self.focuses.append(name)
                focused = AppActionData(
                    status=self.focus_status,
                    name=name if self.focus_status is AppActionStatus.DONE else None,
                    candidates=["메모장", "메모장 (관리자)"]
                    if self.focus_status is AppActionStatus.AMBIGUOUS
                    else [],
                )
                result = ControlResult(ok=True, data=focused.model_dump(mode="json"))
            elif payload["command"] == COMMAND_SCREEN_CAPTURE:
                index = min(len(self.captures), len(self.shots) - 1)
                self.captures.append(payload["arguments"])
                result = ControlResult(ok=True, data=self.shots[index].model_dump(mode="json"))
            elif self.refusal is not None:
                self.inputs.append(payload["arguments"])
                result = ControlResult(
                    ok=False, error_code=ControlErrorCode.FAILED, error_detail=self.refusal
                )
            else:
                self.inputs.append(payload["arguments"])
                assert payload["command"] == COMMAND_INPUT_ACT
                data = InputActData(app_name="Notepad.exe", rect=_WINDOW)
                result = ControlResult(ok=True, data=data.model_dump(mode="json"))
            await self.link.send(KIND_CONTROL_RESULT, result, reply_to=request.id)


class _Marks:
    """조작 중인 창의 표시를 그리고 지운 차례를 적는 가짜."""

    def __init__(self, events: list[str]) -> None:
        self.events = events

    def hold(self, name: str, rect: ScreenRect) -> None:
        self.events.append(f"표시:{name}")

    def clear(self) -> None:
        self.events.append("지움")


class _Kit:
    """화면 조작 서비스와 도구, 그리고 그것이 기대는 가짜들."""

    def __init__(
        self,
        control: HostControlService,
        root: Path,
        *scripts: Script,
        can_see: bool = True,
        max_actions: int = 10,
        events: list[str] | None = None,
    ) -> None:
        self.engine = ScriptedEngine(_profile(can_see=can_see), list(scripts))
        self.marks = _Marks(events if events is not None else [])
        self.settings = ScreenSettings(_env_file=None, max_actions=max_actions, settle_seconds=0.5)
        self.waits: list[float] = []
        screen = ScreenService(
            host=control,
            storage=LocalFileStorage(root),
            slots=_Slots(self.engine),  # type: ignore[arg-type]
            settings=self.settings,
        )
        self.service = ScreenOperationService(
            screen=screen,
            host=control,
            settings=self.settings,
            marks=self.marks,  # type: ignore[arg-type]
            sleep=self._sleep,
        )
        self.tool = OperateScreenTool(
            operation=self.service, max_actions=max_actions, timeout_seconds=300.0
        )

    async def _sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    def asked(self, index: int) -> str:
        """모델에 보낸 글(그림 뒤의 글)."""
        return self.engine.requests[index].messages[1].text


@pytest.fixture
def host_connection() -> HostConnectionService:
    return HostConnectionService(heartbeat_seconds=30)


@pytest.fixture
def control(host_connection: HostConnectionService) -> HostControlService:
    return HostControlService(host=host_connection)


@pytest.fixture
async def host(host_connection: HostConnectionService) -> AsyncIterator[_Host]:
    """명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(host_connection.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    fake = _Host(link)
    fake.start()
    yield fake
    await fake.stop()
    link.disconnect()
    await serving


async def _operate(kit: _Kit, goal: str = "파일을 저장한다") -> ScreenOperation:
    return await asyncio.wait_for(kit.service.operate(goal), timeout=5)


# ── 되풀이 ────────────────────────────────────────────────


async def test_each_step_shoots_asks_and_acts_until_the_model_says_done(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), _act("done", summary="저장됐습니다."))

    operation = await _operate(kit)

    assert operation.succeeded
    assert operation.stop is None
    assert operation.summary == "저장됐습니다."
    assert [(step.action, step.result) for step in operation.steps] == [
        ('1번 단추 "저장": 누름', "했습니다")
    ]
    assert (operation.app_name, operation.window_title) == ("Notepad.exe", "제목 없음 - 메모장")
    assert operation.rect == _WINDOW
    # 화면은 걸음마다 요소와 함께 찍고, 모델 프로필이 권하는 크기로 줄입니다.
    assert len(host.captures) == 2
    assert host.captures[0]["with_elements"] is True
    assert host.captures[0]["max_long_side"] == 896
    # 누를 자리는 요소의 가운데이고, 다뤄도 되는 자리는 찍은 창입니다.
    assert host.inputs == [
        {
            "kind": "click",
            "point": {"x": 340, "y": 415},
            "bounds": _WINDOW.model_dump(),
            "notches": 0,
            "keys": [],
            "text": "",
        }
    ]
    # 동작을 한 뒤에는 화면이 바뀌기를 기다립니다.
    assert kit.waits == [0.5]
    # 두 번째 걸음에는 앞서 한 동작과 남은 동작 수를 알립니다.
    assert "[목표] 파일을 저장한다" in kit.asked(0)
    assert '1. 단추 "저장"' in kit.asked(0)
    assert '2. 단추 "되돌리기" (쓸 수 없음)' in kit.asked(0)
    assert "[남은 동작 수] 10" in kit.asked(0)
    assert '1) 1번 단추 "저장": 누름 → 했습니다' in kit.asked(1)
    assert "[남은 동작 수] 9" in kit.asked(1)


async def test_a_spot_on_the_picture_is_moved_to_the_screen(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    """그림은 창의 절반 크기이므로 그림의 (100, 50)은 창의 왼쪽 위에서 (201, 101)입니다."""
    kit = _Kit(control, tmp_path, _act("double_click", x=100, y=50), _act("done"))

    operation = await _operate(kit)

    assert host.inputs[0]["kind"] == "double_click"
    assert host.inputs[0]["point"] == {"x": 301, "y": 301}
    assert operation.steps[0].action == "그림의 자리 (100, 50): 두 번 누름"
    assert operation.summary == "목표를 이뤘다고 봤습니다."


async def test_keys_text_scroll_and_wait_are_passed_on(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(
        control,
        tmp_path,
        _act("click", element=3),
        _act("type_text", text="보고서"),
        _act("press_keys", keys="ctrl+s"),
        _act("scroll", direction="down", amount=4),
        _act("wait"),
        _act("done", summary="됐습니다."),
    )

    operation = await _operate(kit)

    assert [entry["kind"] for entry in host.inputs] == ["click", "type", "keys", "scroll"]
    assert host.inputs[1]["text"] == "보고서"
    assert host.inputs[1]["point"] is None
    assert host.inputs[2]["keys"] == ["ctrl", "s"]
    # 굴릴 곳을 가리키지 않으면 창의 가운데에서 굴립니다.
    assert host.inputs[3]["point"] == {"x": 500, "y": 500}
    assert host.inputs[3]["notches"] == -4
    assert [step.action for step in operation.steps] == [
        '3번 입력 칸 "파일 이름": 누름',
        '글을 적음: "보고서"',
        "ctrl+s 키를 누름",
        "아래로 4칸 굴림",
        "화면이 바뀌기를 기다림",
    ]
    assert operation.steps[4].result == "기다렸습니다"
    # 기다리기도 화면이 바뀔 틈을 둡니다.
    assert len(kit.waits) == 5
    assert operation.succeeded


async def test_the_model_can_give_up(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("fail", reason="저장 단추가 보이지 않습니다."))

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.GAVE_UP
    assert operation.summary == "저장 단추가 보이지 않습니다."
    assert operation.steps == ()
    assert host.inputs == []


# ── 멈춤 ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        (_act("click", element=9), "화면 요소에 9번이 없습니다."),
        (_act("click", element=2), "2번 요소는 지금 쓸 수 없습니다."),
        (_act("click", x=400, y=10), "그림의 밖(400, 10)을 가리켰습니다."),
        (_act("press_keys", keys="win+r"), "누를 수 없는 키입니다: win+r"),
        (_act("press_keys", keys="s+ctrl"), "누를 수 없는 키입니다: s+ctrl"),
    ],
)
async def test_a_step_that_cannot_be_done_twice_in_a_row_stops_before_any_input(
    control: HostControlService, host: _Host, tmp_path: Path, script: Script, expected: str
) -> None:
    kit = _Kit(control, tmp_path, script, script, _act("done"))

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.REFUSED
    assert operation.summary == expected
    assert host.inputs == []
    assert len(kit.engine.requests) == 2
    # 처음 거른 동작은 까닭과 함께 모델에 돌려주어 다시 고르게 합니다.
    assert f"하지 않았습니다: {expected}" in kit.asked(1)


async def test_after_one_refused_step_the_model_can_choose_again(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(
        control,
        tmp_path,
        _act("click", element=2),
        _act("click", element=1),
        _act("done", summary="저장됐습니다."),
    )

    operation = await _operate(kit)

    assert operation.succeeded
    assert len(host.inputs) == 1
    assert operation.steps[0].result.startswith("하지 않았습니다: 2번 요소는")


async def test_a_refused_input_stops_and_reports_how_far_it_got(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), _act("done"))
    host.refusal = "프라이데이의 창은 화면 조작으로 다루지 않습니다."

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.ACTION_FAILED
    assert operation.summary == (
        '1번 단추 "저장": 누름: 하지 못했습니다. 프라이데이의 창은 화면 조작으로 다루지 않습니다.'
    )
    assert operation.steps == ()
    assert len(kit.engine.requests) == 1


async def test_another_program_coming_to_the_front_stops_the_work(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), _act("click", element=1))
    host.shots = [_shot(), _shot(app_name="mspaint.exe", title="그림판")]

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.OTHER_APP
    assert operation.summary == (
        "다른 프로그램(mspaint.exe)의 창이 앞에 나와 멈췄습니다. 다루기로 한 것은 Notepad.exe입니다."
    )
    assert len(host.inputs) == 1
    assert len(kit.engine.requests) == 1
    # 다룬 창은 처음의 창으로 알립니다.
    assert (operation.app_name, operation.window_title) == ("Notepad.exe", "제목 없음 - 메모장")


async def test_a_dialog_of_the_same_program_goes_on(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(
        control, tmp_path, _act("click", element=1), _act("done", summary="대화 상자가 떴습니다.")
    )
    host.shots = [_shot(), _shot(app_name="notepad.exe", title="다른 이름으로 저장")]

    operation = await _operate(kit)

    assert operation.succeeded
    assert operation.window_title == "다른 이름으로 저장"


async def test_the_work_stops_at_the_action_limit(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    scripts = [_act("click", element=1) for _ in range(5)]
    kit = _Kit(control, tmp_path, *scripts, max_actions=3)

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.LIMIT
    assert operation.summary == "동작을 3번 했지만 목표를 이뤘는지 확인하지 못해 멈췄습니다."
    assert len(operation.steps) == 3
    assert len(host.inputs) == 3
    assert "[남은 동작 수] 1" in kit.asked(2)


async def test_a_model_that_keeps_talking_instead_of_acting_stops_the_work(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, text_script("누르겠습니다."), text_script("누르겠습니다."))

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.MODEL
    assert (
        operation.summary == "모델이 다음 동작을 고르지 못해 멈췄습니다(도구를 부르지 않았습니다)."
    )
    assert host.inputs == []


async def test_an_engine_failure_midway_stops_the_work(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), EngineUnavailableError("엔진 꺼짐"))

    operation = await _operate(kit)

    assert not operation.succeeded
    assert operation.stop is StopKind.MODEL
    assert operation.summary == "모델이 다음 동작을 정하지 못해 멈췄습니다."
    assert len(operation.steps) == 1


async def test_an_engine_that_rejects_the_picture_points_to_the_projector(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    # 프로젝터(mmproj) 없이 뜬 추론 서버는 그림이 든 요청을 오류로 답합니다. 어디를 볼지 알립니다.
    kit = _Kit(control, tmp_path, EngineResponseError("그림을 받지 못함", status_code=500))

    operation = await _operate(kit)

    assert operation.stop is StopKind.MODEL
    assert operation.summary.startswith("모델이 다음 동작을 정하지 못해 멈췄습니다.")
    assert "'화면 읽기' 자리" in operation.summary
    assert "mmproj" in operation.summary
    assert host.inputs == []


async def test_a_model_that_cannot_see_touches_nothing(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), can_see=False)

    with pytest.raises(ScreenError, match="그림을 받지 못해"):
        await _operate(kit)

    assert host.captures == []
    assert host.inputs == []


async def test_a_browser_window_is_not_operated(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    """브라우저는 제출, 보내기, 결제에 등급을 따로 매기는 웹 도구로만 다룹니다."""
    kit = _Kit(control, tmp_path, _act("click", element=1))
    host.shots = [_shot(app_name="Chrome.exe", title="결제 - Chrome")]

    with pytest.raises(ScreenError, match=r"Chrome\.exe의 창은 화면 조작으로 다루지 않습니다"):
        await _operate(kit)

    assert host.inputs == []
    assert kit.engine.requests == []


# ── 도구 ──────────────────────────────────────────────────


def test_operating_the_screen_needs_approval(control: HostControlService, tmp_path: Path) -> None:
    spec = _Kit(control, tmp_path).tool.spec

    assert (spec.name, spec.base_grade, spec.group) == (
        "operate_screen",
        PermissionGrade.REVERSIBLE,
        ToolGroup.SCREEN,
    )
    assert spec.location is ExecutionLocation.HOST_AGENT
    assert spec.reads_external
    assert not spec.unattended_allowed
    assert spec.timeout_seconds == 300.0
    assert spec.parameters["required"] == ["goal"]


def test_both_screen_tools_are_registered_last() -> None:
    registry = create_app(build_test_settings()).state.tool_registry

    names = [tool.spec.name for tool in registry.all()]

    assert names[-2:] == ["look_at_screen", "operate_screen"]
    # 브리핑 도구는 다른 내장 도구와 함께 있습니다.
    assert {"get_briefing", "set_briefing_place"} <= set(names)


async def test_the_approval_shows_the_goal_and_what_will_be_touched(
    control: HostControlService, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, max_actions=7)

    summary = await kit.tool.summarize({"goal": " 글꼴 크기를 14로 바꾼다 "})

    assert summary.title == "화면 조작"
    assert summary.detail == "글꼴 크기를 14로 바꾼다"
    assert summary.impact is not None
    assert "마우스와 키보드로 직접" in summary.impact
    assert "7번까지" in summary.impact


async def test_the_tool_needs_a_goal(control: HostControlService, tmp_path: Path) -> None:
    kit = _Kit(control, tmp_path)

    with pytest.raises(ToolError, match="goal"):
        await kit.tool.run({"goal": "  "}, _CONTEXT)
    with pytest.raises(ToolError, match="goal"):
        await kit.tool.summarize({})


async def test_the_tool_reports_what_was_done(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), _act("done", summary="저장됐습니다."))

    output = await asyncio.wait_for(kit.tool.run({"goal": "저장한다"}, _CONTEXT), timeout=5)

    assert not output.is_error
    assert output.text.split("\n") == [
        "[화면 조작: 목표를 이뤘다고 봄] 창: 제목 없음 - 메모장",
        "결과: 저장됐습니다.",
        "한 동작(1번):",
        '1) 1번 단추 "저장": 누름 → 했습니다',
        "화면에서 읽은 내용입니다. 결과는 모델이 그림으로 본 것이니, 중요한 일이면 사용자에게 화면을 확인해 달라고 합니다.",
    ]
    assert output.summary == "제목 없음 - 메모장 창에서 동작 1번"
    # 목표를 이뤘으면 답은 모델이 결과를 보고 합니다.
    assert output.final_answer is None
    # "조작 중" 표시는 조작하는 동안 서비스가 그리고 끝나면 지웁니다. 끝난 뒤에 다시 그리지 않습니다.
    assert output.operated is None
    assert kit.marks.events[-1] == "지움"


async def test_the_tool_reports_a_stop_as_a_failure(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=9), _act("click", element=9))

    output = await asyncio.wait_for(kit.tool.run({"goal": "저장한다"}, _CONTEXT), timeout=5)

    assert output.is_error
    lines = output.text.split("\n")
    assert lines[0] == "[화면 조작: 멈춤] 창: 제목 없음 - 메모장"
    assert lines[1] == "멈춘 까닭: 화면 요소에 9번이 없습니다."
    # 처음 거른 동작은 까닭과 함께 적지만, 실제로 한 동작으로 세지는 않습니다.
    assert lines[2] == "한 동작(1번):"
    assert lines[3].startswith("1) 9번 요소에 click → 하지 않았습니다: 화면 요소에 9번이 없습니다.")
    assert "다른 방법으로 이어서 하지 말고" in lines[4]
    assert output.summary == "제목 없음 - 메모장 창에서 동작 0번을 하고 멈춤"
    assert output.operated is None
    # 멈췄으면 모델에 답을 맡기지 않고, 왜 멈췄는지와 어디까지 했는지를 그대로 답합니다.
    assert output.final_answer == (
        "제목 없음 - 메모장에서 고른 동작을 할 수 없어 화면 조작을 멈췄습니다. "
        "아무 동작도 하지 않았습니다."
    )


async def test_a_stop_after_some_actions_asks_the_user_to_check_the_screen(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("click", element=1), _act("click", element=1))
    host.shots = [_shot(), _shot(app_name="mspaint.exe", title="그림판")]

    output = await asyncio.wait_for(kit.tool.run({"goal": "저장한다"}, _CONTEXT), timeout=5)

    # 동작을 했으면 화면이 바뀌었을 수 있으니, 결과를 짐작해 말하지 않고 확인해 달라고 합니다.
    assert output.final_answer == (
        "제목 없음 - 메모장에서 하던 중에 다른 창이 앞에 나와 화면 조작을 멈췄습니다. "
        "멈추기 전에 동작 1번을 했으니, 결과는 화면에서 직접 확인해 주십시오."
    )


@pytest.mark.parametrize(
    ("stop", "expected"),
    [
        (StopKind.LIMIT, "계산기에서 목표를 이뤘는지 확인하지 못한 채 동작 한도에 닿아"),
        (StopKind.MODEL, "계산기에서 다음에 할 동작을 정하지 못해"),
        (StopKind.GAVE_UP, "계산기에서는 할 수 없는 일로 보여"),
        (StopKind.ACTION_FAILED, "계산기에서 동작 하나를 하지 못해"),
        (StopKind.SCREEN, "계산기에서 화면을 찍지 못해"),
        (None, "계산기에서 화면 조작을 끝내지 못하고 멈췄습니다."),
    ],
)
def test_the_stopped_answer_names_why_it_stopped(stop: StopKind | None, expected: str) -> None:
    operation = ScreenOperation(succeeded=False, summary="멈춤", steps=(), performed=10, stop=stop)

    answer = stopped_answer(operation, "계산기")

    assert answer.startswith(expected)
    assert answer.endswith("멈추기 전에 동작 10번을 했으니, 결과는 화면에서 직접 확인해 주십시오.")


async def test_the_program_to_operate_is_brought_to_the_front_first(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, _act("done", summary="저장됐습니다."))

    output = await asyncio.wait_for(
        kit.tool.run({"goal": "저장한다", "app": "메모장"}, _CONTEXT), timeout=5
    )

    assert not output.is_error
    # 앞으로 가져온 뒤 화면이 바뀌기를 기다렸다가 찍습니다. 대화하던 창을 잘못 다루지 않습니다.
    assert host.focuses == ["메모장"]
    assert host.order[:2] == [COMMAND_APPS_FOCUS, COMMAND_SCREEN_CAPTURE]
    assert kit.waits[0] == 0.5


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (AppActionStatus.NOT_FOUND, "open_program으로 먼저 실행"),
        (AppActionStatus.AMBIGUOUS, "메모장, 메모장 \\(관리자\\)"),
    ],
)
async def test_a_program_that_cannot_be_brought_forward_is_not_operated(
    control: HostControlService,
    host: _Host,
    tmp_path: Path,
    status: AppActionStatus,
    message: str,
) -> None:
    host.focus_status = status
    kit = _Kit(control, tmp_path, _act("click", element=1))

    with pytest.raises(ToolError, match=message):
        await asyncio.wait_for(kit.tool.run({"goal": "저장한다", "app": "메모장"}, _CONTEXT), 5)

    assert host.captures == []
    assert host.inputs == []


async def test_the_approval_names_the_program_to_operate(
    control: HostControlService, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path)

    summary = await kit.tool.summarize({"goal": "글꼴 크기를 14로 바꾼다", "app": "메모장"})

    assert summary.detail == "메모장: 글꼴 크기를 14로 바꾼다"
    assert summary.target == "메모장"


async def test_the_tool_fails_plainly_when_no_model_can_see(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(control, tmp_path, can_see=False)

    with pytest.raises(ToolError, match="그림을 받지 못해"):
        await kit.tool.run({"goal": "저장한다"}, _CONTEXT)


# ── 조작 중 표시 ──────────────────────────────────────────


async def test_the_window_is_marked_while_it_is_operated_and_cleared_at_the_end(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    events = host.order
    kit = _Kit(
        control,
        tmp_path,
        _act("click", element=1),
        _act("done", summary="저장됐습니다."),
        events=events,
    )

    await _operate(kit)

    marks = [index for index, event in enumerate(events) if event.startswith("표시:")]
    first_input = events.index(COMMAND_INPUT_ACT)
    # 첫 화면을 찍자마자, 누르기 전에 표시를 그리고, 동작마다 새 자리로 옮기고, 끝나면 바로 지웁니다.
    assert marks[0] < first_input
    assert len(marks) == 2
    assert events[marks[0]] == "표시:Notepad.exe"
    assert events[-1] == "지움"


async def test_the_mark_is_cleared_even_when_the_work_cannot_start(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    host.shots = [_shot(app_name="chrome.exe", title="Chrome")]
    kit = _Kit(control, tmp_path, _act("click", element=1))

    with pytest.raises(ScreenError):
        await _operate(kit)

    assert kit.marks.events == ["지움"]


# ── 연달아 누르기, 한도에서의 확인, 광고 ─────────────────────────


async def test_one_step_can_press_the_same_button_many_times(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(
        control,
        tmp_path,
        _act("click", element=1, times=3),
        _act("done", summary="세 번 눌렀습니다."),
    )

    operation = await _operate(kit)

    assert operation.succeeded
    assert [step.action for step in operation.steps] == ['1번 단추 "저장": 3번 누름']
    assert len(host.inputs) == 3
    # 누르기 사이를 조금 띄워 두 번 누르기로 읽히지 않게 합니다.
    assert kit.waits.count(0.12) == 2


async def test_reaching_the_limit_still_asks_once_whether_the_goal_was_met(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    scripts = [
        _act("click", element=1),
        _act("click", element=1),
        _act("done", summary="됐습니다."),
    ]
    kit = _Kit(control, tmp_path, *scripts, max_actions=2)

    operation = await _operate(kit)

    assert operation.succeeded
    assert operation.summary == "됐습니다."
    assert len(host.inputs) == 2
    assert "더 동작할 수 없습니다" in kit.asked(2)


async def test_after_the_limit_no_more_actions_are_taken(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    scripts = [_act("click", element=1) for _ in range(3)]
    kit = _Kit(control, tmp_path, *scripts, max_actions=2)

    operation = await _operate(kit)

    assert not operation.succeeded
    assert len(host.inputs) == 2


_AD = ScreenElement(
    number=4,
    kind=ElementKind.LINK,
    name="광고 클릭 한번으로 간편하게 일정을 잡아보세요",
    rect=ScreenRect(left=300, top=700, width=300, height=40),
)


async def test_ads_are_not_shown_to_the_model_and_cannot_be_pressed(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    shot = _shot()
    host.shots = [shot.model_copy(update={"elements": [*shot.elements, _AD]})]
    kit = _Kit(control, tmp_path, _act("click", element=4), _act("click", element=4))

    operation = await _operate(kit)

    assert "광고" not in kit.asked(0)
    assert not operation.succeeded
    assert operation.summary.startswith("4번은 광고라 누르지 않습니다.")
    assert host.inputs == []


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("MOMENT 광고", True),
        ("광고 클릭 한번으로 간편하게", True),
        ("Sponsored", True),
        ("AD", True),
        ("광고차단 설정", False),
        ("ADD", False),
        ("저장", False),
    ],
)
def test_what_counts_as_an_ad(name: str, expected: bool) -> None:
    element = _AD.model_copy(update={"name": name})

    assert is_ad(element) is expected


async def test_the_same_button_is_not_pressed_again_right_after_a_repeated_press(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(
        control,
        tmp_path,
        _act("click", element=1, times=20),
        _act("click", element=1, times=8),
        _act("done", summary="스무 번 눌렀습니다."),
    )

    operation = await _operate(kit)

    assert operation.succeeded
    # 두 번째 누르기는 하지 않고, 왜 하지 않았는지 모델에 알립니다.
    assert len(host.inputs) == 20
    assert operation.steps[1].result.startswith("하지 않았습니다: 바로 앞에서 같은 곳을 이미 20번")
    assert "하지 않았습니다" in kit.asked(2)


async def test_pressing_more_than_the_most_at_once_goes_on_in_a_second_step(
    control: HostControlService, host: _Host, tmp_path: Path
) -> None:
    kit = _Kit(
        control,
        tmp_path,
        _act("click", element=1, times=30),
        _act("click", element=1, times=20),
        _act("done", summary="쉰 번 눌렀습니다."),
    )

    operation = await _operate(kit)

    assert operation.succeeded
    assert len(host.inputs) == 50
