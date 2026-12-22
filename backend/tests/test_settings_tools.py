"""
@file test_settings_tools.py
@description 시스템 설정 도구(SVC-BLT-04)의 등급, 요약, 호스트 에이전트에 보내는 명령과 결과의 글을 확인합니다(PC-03).
@module backend.tests.test_settings_tools

테스트가 호스트 에이전트 노릇을 합니다. 실제 음량이나 무선 장치는 건드리지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel

from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.base import Tool, ToolContext, ToolError, ToolOutput
from backend.app.tools.settings_tools import ChangeSystemSettingTool, GetSystemSettingsTool
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_SETTINGS_GET,
    COMMAND_SETTINGS_SET,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
    SystemSetting,
    SystemSettingChangeData,
    SystemSettingsData,
)

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.SCREEN,
    now=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
)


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


async def _answered(
    tool: Tool, arguments: dict[str, Any], agent: FakeAgentLink, result: BaseModel
) -> tuple[dict[str, Any], ToolOutput]:
    """도구를 한 번 돌리고, 호스트 에이전트가 받은 요청과 도구가 낸 결과를 돌려줍니다."""
    running = asyncio.create_task(tool.run(arguments, _CONTEXT))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=result.model_dump(mode="json")),
        reply_to=request.id,
    )
    return request.payload, await running


# ── 등급과 요약 ───────────────────────────────────────────


def test_reading_is_free_and_changing_is_light(control: HostControlService) -> None:
    tools: list[Tool] = [GetSystemSettingsTool(host=control), ChangeSystemSettingTool(host=control)]

    described = [
        (tool.spec.name, tool.spec.base_grade, tool.spec.unattended_allowed) for tool in tools
    ]

    assert described == [
        ("get_system_settings", PermissionGrade.READ, True),
        ("change_system_setting", PermissionGrade.LIGHT, False),
    ]
    assert all(tool.spec.location is ExecutionLocation.HOST_AGENT for tool in tools)
    assert all(tool.spec.group is ToolGroup.SYSTEM_SETTINGS for tool in tools)


@pytest.mark.parametrize(
    "arguments",
    [
        {"setting": "volume", "level": 0},
        {"setting": "brightness", "change": -30},
        {"setting": "wifi", "on": False},
        {"setting": "bluetooth", "on": True},
    ],
)
def test_no_setting_raises_the_grade_by_itself(
    control: HostControlService, arguments: dict[str, Any]
) -> None:
    # 도구 창의 표대로 시스템 설정은 올라가는 경우가 없습니다.
    tool = ChangeSystemSettingTool(host=control)

    decided = decide_grade(tool, arguments, after_external_content=False)

    assert (decided.grade, decided.reasons) == (PermissionGrade.LIGHT, ())


def test_changes_after_outside_content_need_approval(control: HostControlService) -> None:
    # 웹 페이지 같은 바깥의 글을 읽은 뒤에는 설정을 바꾸는 일도 승인을 받습니다(SEC-03).
    changed = decide_grade(
        ChangeSystemSettingTool(host=control),
        {"setting": "wifi", "on": False},
        after_external_content=True,
    )
    read = decide_grade(GetSystemSettingsTool(host=control), {}, after_external_content=True)

    assert changed.grade is PermissionGrade.REVERSIBLE
    assert read.grade is PermissionGrade.READ


@pytest.mark.parametrize(
    ("arguments", "target"),
    [
        ({"setting": "volume", "level": 30}, "음량 30%"),
        ({"setting": "volume", "change": 10}, "음량 +10"),
        ({"setting": "brightness", "change": -20}, "화면 밝기 -20"),
        ({"setting": "mute", "on": True}, "음소거 켜기"),
        ({"setting": "wifi", "on": False}, "Wi-Fi 끄기"),
        ({"setting": "bluetooth", "on": True}, "블루투스 켜기"),
        # 모양이 틀린 요청도 요약은 낼 수 있어야 합니다(실행에서 거절).
        ({"setting": "wifi", "level": 3}, "wifi"),
    ],
)
async def test_summary_says_what_will_change(
    control: HostControlService, arguments: dict[str, Any], target: str
) -> None:
    summary = await ChangeSystemSettingTool(host=control).summarize(arguments)

    assert (summary.title, summary.target) == ("시스템 설정 변경", target)


# ── 읽기 ─────────────────────────────────────────────────────


async def test_current_settings_are_reported(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    state = SystemSettingsData(
        volume=35, is_muted=True, brightness=80, wifi_on=True, bluetooth_on=False
    )

    request, output = await _answered(GetSystemSettingsTool(host=control), {}, agent, state)

    assert request["command"] == COMMAND_SETTINGS_GET
    assert output.text.splitlines() == [
        "[시스템 설정]",
        "음량: 35% (음소거)",
        "화면 밝기: 80%",
        "Wi-Fi: 켜짐",
        "블루투스: 꺼짐",
    ]
    assert output.summary == "음량 35% · 밝기 80%"


async def test_what_this_pc_cannot_read_is_said_to_be_unknown(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    # 데스크톱의 모니터처럼 읽을 수 없는 값은 지어내지 않습니다.
    state = SystemSettingsData(
        volume=50, is_muted=False, brightness=None, wifi_on=None, bluetooth_on=True
    )

    _, output = await _answered(GetSystemSettingsTool(host=control), {}, agent, state)

    assert "음량: 50%" in output.text
    assert "화면 밝기: 알 수 없음(이 PC에서 읽을 수 없음)" in output.text
    assert "Wi-Fi: 알 수 없음(이 PC에서 읽을 수 없음)" in output.text
    assert "블루투스: 켜짐" in output.text


# ── 바꾸기 ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("arguments", "result", "text"),
    [
        (
            {"setting": "volume", "level": 30},
            SystemSettingChangeData(setting=SystemSetting.VOLUME, level=30, previous_level=50),
            "음량을 50%에서 30%로 바꿨습니다.",
        ),
        (
            {"setting": "volume", "change": 10},
            SystemSettingChangeData(
                setting=SystemSetting.VOLUME, level=60, previous_level=50, unmuted=True
            ),
            "음량을 50%에서 60%로 바꿨습니다. 음소거도 풀었습니다.",
        ),
        (
            # 이미 끝 값이라 더 올라가지 않았으면 바꿨다고 하지 않습니다.
            {"setting": "volume", "change": 10},
            SystemSettingChangeData(setting=SystemSetting.VOLUME, level=100, previous_level=100),
            "음량은 그대로 100%입니다.",
        ),
        (
            # 모니터가 받아들인 값이 시킨 값과 달라도, 실제로 된 값을 말합니다.
            {"setting": "brightness", "level": 45},
            SystemSettingChangeData(setting=SystemSetting.BRIGHTNESS, level=40, previous_level=70),
            "화면 밝기를 70%에서 40%로 바꿨습니다.",
        ),
        (
            {"setting": "mute", "on": True},
            SystemSettingChangeData(setting=SystemSetting.MUTE, on=True, previous_on=False),
            "음소거를 켰습니다.",
        ),
        (
            {"setting": "wifi", "on": False},
            SystemSettingChangeData(setting=SystemSetting.WIFI, on=False, previous_on=True),
            "Wi-Fi를 껐습니다.",
        ),
        (
            {"setting": "bluetooth", "on": True},
            SystemSettingChangeData(setting=SystemSetting.BLUETOOTH, on=True, previous_on=True),
            "블루투스는 이미 켜짐 상태입니다.",
        ),
    ],
)
async def test_change_reports_the_value_that_was_really_set(
    control: HostControlService,
    agent: FakeAgentLink,
    arguments: dict[str, Any],
    result: SystemSettingChangeData,
    text: str,
) -> None:
    request, output = await _answered(
        ChangeSystemSettingTool(host=control), arguments, agent, result
    )

    assert request["command"] == COMMAND_SETTINGS_SET
    sent = {key: value for key, value in request["arguments"].items() if value is not None}
    assert sent == arguments
    assert output.text == text


@pytest.mark.parametrize(
    "arguments",
    [
        {"setting": "volume"},
        {"setting": "volume", "level": 30, "change": 10},
        {"setting": "volume", "level": 130},
        {"setting": "brightness", "on": True},
        {"setting": "wifi"},
        {"setting": "wifi", "level": 50},
        {"setting": "airplane", "on": True},
    ],
)
async def test_arguments_that_do_not_fit_the_setting_are_refused_before_asking(
    control: HostControlService, agent: FakeAgentLink, arguments: dict[str, Any]
) -> None:
    with pytest.raises(ToolError, match="인자가 설정과 맞지 않습니다"):
        await ChangeSystemSettingTool(host=control).run(arguments, _CONTEXT)

    # 호스트 에이전트에는 아무것도 보내지 않았습니다.
    assert agent.pending_kinds() == []


async def test_what_this_pc_cannot_change_is_passed_on(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = ChangeSystemSettingTool(host=control)
    running = asyncio.create_task(tool.run({"setting": "brightness", "level": 50}, _CONTEXT))
    request = await agent.receive()
    detail = "이 PC의 모니터는 프로그램으로 밝기를 바꿀 수 없습니다. 모니터의 단추로 바꿔야 합니다."
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=False, error_code=ControlErrorCode.UNSUPPORTED, error_detail=detail),
        reply_to=request.id,
    )

    with pytest.raises(ToolError, match=r"시스템 설정을 바꾸지 못했습니다\. 이 PC의 모니터는"):
        await running


# ── 범위를 넘는 값 ─────────────────────────────────────────


@pytest.mark.parametrize(
    ("arguments", "request_text", "fitted"),
    [
        # 100을 넘는 값은 100으로 맞추고, 말한 값을 적어 둡니다(2026-12-22 사용자 결정).
        (
            {"setting": "volume", "level": 150},
            "소리 150으로 해 줘",
            {"setting": "volume", "level": 100, "asked_level": 150},
        ),
        # 모델이 스스로 100으로 줄여 넣었어도 사용자가 말한 값을 적어 둡니다.
        (
            {"setting": "volume", "level": 100},
            "소리 150으로 해 줘",
            {"setting": "volume", "level": 100, "asked_level": 150},
        ),
        # 범위 안의 값은 건드리지 않습니다.
        (
            {"setting": "volume", "level": 100},
            "소리 100으로 해 줘",
            {"setting": "volume", "level": 100},
        ),
        (
            {"setting": "volume", "level": 30},
            "소리 30으로 해 줘",
            {"setting": "volume", "level": 30},
        ),
    ],
)
def test_a_level_out_of_range_is_limited_and_the_spoken_value_is_kept(
    control: HostControlService,
    arguments: dict[str, Any],
    request_text: str,
    fitted: dict[str, Any],
) -> None:
    tool = ChangeSystemSettingTool(host=control)

    assert tool.fit_to_request(tool.normalize(arguments), request_text) == fitted


async def test_a_limited_level_is_told_to_the_user(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    result = SystemSettingChangeData(setting=SystemSetting.VOLUME, level=100, previous_level=30)
    arguments = {"setting": "volume", "level": 100, "asked_level": 150}

    request, output = await _answered(
        ChangeSystemSettingTool(host=control), arguments, agent, result
    )

    # 호스트 에이전트에는 맞춘 값만 보냅니다.
    sent = {key: value for key, value in request["arguments"].items() if value is not None}
    assert sent == {"setting": "volume", "level": 100}
    assert output.text.startswith(
        "사용자가 말한 150은(는) 범위(0~100)를 벗어나 최대인 100으로 맞췄습니다."
    )
    assert "'최대가 100이라 100으로 맞췄습니다'라고 꼭 알려 주세요." in output.text
    assert output.summary == "음량 100% (말한 값 150)"
