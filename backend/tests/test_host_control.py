"""
@file test_host_control.py
@description 호스트 에이전트에 명령을 보내고 결과를 기다리는 서비스와, PC 상태 조회 도구를 확인합니다(SVC-HOST, PC-05).
@module backend.tests.test_host_control

테스트가 호스트 에이전트 노릇을 합니다. 실제 PC의 상태는 읽지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from backend.app.schemas.system import GpuMemoryView
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import (
    HostCommandFailedError,
    HostControlService,
    HostUnavailableError,
)
from backend.app.tools.base import ToolContext, ToolError, ToolOutput
from backend.app.tools.system_tools import SystemStatusTool, format_bytes
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_SYSTEM_STATUS,
    KIND_CONTROL_CANCEL,
    KIND_CONTROL_REQUEST,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
    DiskUsage,
    ProcessUsage,
    SystemStatusArguments,
    SystemStatusData,
)

_GB = 1024**3
_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.SCREEN,
    now=datetime(2026, 12, 1, 7, 30, tzinfo=UTC),
)
_STATUS = SystemStatusData(
    cpu_percent=23.4,
    cpu_count=16,
    memory_total_bytes=32 * _GB,
    memory_used_bytes=12 * _GB,
    disks=[DiskUsage(mount="C:\\", total_bytes=500 * _GB, used_bytes=200 * _GB)],
    network_sent_bytes_per_second=1536.0,
    network_received_bytes_per_second=3 * 1024 * 1024,
    process_count=212,
    top_by_memory=[
        ProcessUsage(
            name="chrome.exe", pid=4120, process_count=24, cpu_percent=12.0, memory_bytes=3 * _GB
        ),
        ProcessUsage(name="Code.exe", pid=988, cpu_percent=3.0, memory_bytes=_GB),
    ],
    top_by_cpu=[
        ProcessUsage(name="game.exe", pid=77, cpu_percent=180.0, memory_bytes=2 * _GB),
    ],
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


def _ask(
    control: HostControlService, timeout_seconds: float = 5.0
) -> asyncio.Task[SystemStatusData]:
    """PC 상태를 읽으라는 명령을 보내기 시작합니다."""
    return asyncio.create_task(
        control.run(
            COMMAND_SYSTEM_STATUS,
            SystemStatusArguments(process_limit=3),
            SystemStatusData,
            timeout_seconds=timeout_seconds,
        )
    )


async def test_command_is_sent_and_its_result_is_returned(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    asking = _ask(control)

    request = await agent.receive()
    assert request.kind == KIND_CONTROL_REQUEST
    assert request.payload == {
        "command": COMMAND_SYSTEM_STATUS,
        "arguments": {"process_limit": 3},
        "timeout_seconds": 5.0,
    }
    result = ControlResult(ok=True, data=_STATUS.model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, result, reply_to=request.id)

    assert await asking == _STATUS


async def test_results_reach_the_command_that_asked(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    first, second = _ask(control), _ask(control)
    first_request, second_request = await agent.receive(), await agent.receive()
    other = _STATUS.model_copy(update={"cpu_count": 4})

    # 답이 보낸 순서와 다르게 와도 요청의 식별 값으로 짝을 찾습니다.
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=other.model_dump(mode="json")),
        reply_to=second_request.id,
    )
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=_STATUS.model_dump(mode="json")),
        reply_to=first_request.id,
    )

    assert (await first).cpu_count == 16
    assert (await second).cpu_count == 4


async def test_failure_reported_by_the_agent_is_raised_with_its_reason(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    asking = _ask(control)
    request = await agent.receive()
    failure = ControlResult(
        ok=False, error_code=ControlErrorCode.UNSUPPORTED, error_detail="할 수 없는 명령입니다."
    )

    await agent.send(KIND_CONTROL_RESULT, failure, reply_to=request.id)

    with pytest.raises(HostCommandFailedError, match="할 수 없는 명령입니다") as raised:
        await asking
    assert raised.value.code is ControlErrorCode.UNSUPPORTED


async def test_result_of_the_wrong_shape_is_a_failure(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    asking = _ask(control)
    request = await agent.receive()

    await agent.send(
        KIND_CONTROL_RESULT, ControlResult(ok=True, data={"cpu": "many"}), reply_to=request.id
    )

    with pytest.raises(HostCommandFailedError, match="결과의 모양"):
        await asking


async def test_command_without_an_agent_is_refused(control: HostControlService) -> None:
    with pytest.raises(HostUnavailableError, match="붙어 있지 않습니다"):
        await _ask(control)


async def test_agent_that_cannot_take_commands_is_not_asked(
    host: HostConnectionService, control: HostControlService
) -> None:
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello()

    with pytest.raises(HostUnavailableError):
        await _ask(control)

    assert link.pending_kinds() == []
    link.disconnect()
    await serving


async def test_agent_leaving_fails_the_commands_in_flight(
    host: HostConnectionService, control: HostControlService
) -> None:
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    asking = _ask(control)
    await link.receive()

    link.disconnect()
    await serving

    with pytest.raises(HostUnavailableError, match="연결이 끊겨"):
        await asking


async def test_silent_agent_is_given_up_on_and_told_to_stop(
    control: HostControlService, agent: FakeAgentLink, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backend.app.services.host_control_service._REPLY_MARGIN_SECONDS", 0.05)
    asking = _ask(control, timeout_seconds=0.05)
    request = await agent.receive()

    with pytest.raises(HostCommandFailedError, match="시간 안에 답하지") as raised:
        await asking

    assert raised.value.code is ControlErrorCode.TIMED_OUT
    assert await agent.expect(KIND_CONTROL_CANCEL) == {"request_id": request.id}


async def test_stopping_the_turn_tells_the_agent_to_stop(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    asking = _ask(control)
    request = await agent.receive()

    # 사용자가 멈추라고 해서 도구의 실행이 취소된 경우입니다(AG-03).
    asking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asking

    assert await agent.expect(KIND_CONTROL_CANCEL) == {"request_id": request.id}
    # 뒤늦게 온 답은 버립니다.
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=_STATUS.model_dump(mode="json")),
        reply_to=request.id,
    )
    await agent.sync()


# ── PC 상태 조회 도구 ─────────────────────────────────────


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0B"),
        (1023, "1023B"),
        (1536, "1.5KB"),
        (12 * _GB, "12.0GB"),
        (5 * 1024 * _GB, "5.0TB"),
        (5000 * 1024 * _GB, "5000.0TB"),
    ],
)
def test_sizes_are_written_for_people(size: int, expected: str) -> None:
    assert format_bytes(size) == expected


class _FakeGpuReader:
    """정해 둔 GPU 메모리를 내주는 가짜. 오류를 넣어 두면 그것을 던집니다."""

    def __init__(self, gpu: GpuMemoryView | None = None, *, error: Exception | None = None) -> None:
        self.gpu = gpu
        self.error = error

    async def read_gpu_memory(self) -> GpuMemoryView | None:
        if self.error is not None:
            raise self.error
        return self.gpu


async def _status_output(
    tool: SystemStatusTool, agent: FakeAgentLink, arguments: dict[str, int]
) -> ToolOutput:
    """도구를 돌리고, 가짜 호스트 에이전트가 정해 둔 상태로 답하게 합니다."""
    running = asyncio.create_task(tool.run(dict(arguments), _CONTEXT))
    request = await agent.receive()
    # 프로그램을 붙이지 않을 때도 호스트 에이전트에는 기본 수(5)로 묻습니다.
    assert request.payload["arguments"] == (arguments or {"process_limit": 5})
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=_STATUS.model_dump(mode="json")),
        reply_to=request.id,
    )
    return await running


def test_status_tool_is_a_lookup_that_runs_on_the_host_agent(control: HostControlService) -> None:
    spec = SystemStatusTool(host=control, overview=_FakeGpuReader()).spec

    assert spec.name == "get_system_status"
    assert spec.base_grade is PermissionGrade.READ
    assert spec.location is ExecutionLocation.HOST_AGENT
    assert spec.unattended_allowed


async def test_status_tool_reports_real_values_in_words(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    gpu = _FakeGpuReader(GpuMemoryView(used_mb=22630, total_mb=32768))
    tool = SystemStatusTool(host=control, overview=gpu)

    output = await _status_output(tool, agent, {"process_limit": 2})

    assert output.summary == "CPU 23%, 메모리 38%"
    # 답으로 쓸 요약이 앞에 오고, 전체와 쓴 양을 뒤바꿔 읽지 않게 적습니다.
    lines = output.text.splitlines()
    assert lines[0].startswith("[답하는 법] 사용자가 물은 것만 한두 문장으로 답하세요.")
    assert lines[1] == "[요약] CPU 23%, 메모리 전체 32.0GB 가운데 12.0GB 사용(38%)"
    assert (
        "CPU: 23% (논리 코어 16개)\n"
        "메모리: 전체 32.0GB 가운데 12.0GB 사용(38%)\n"
        "GPU 메모리: 전체 32.0GB 가운데 22.1GB 사용(69%)\n"
        "디스크: C:\\ 전체 500.0GB 가운데 200.0GB 사용(40%)\n"
        "네트워크: 보내기 초당 1.5KB, 받기 초당 3.0MB\n"
        "실행 중인 프로세스: 212개\n"
    ) in output.text
    assert "1. chrome.exe: 메모리 3.0GB, CPU 12%, 프로세스 24개" in output.text
    assert "2. Code.exe: 메모리 1.0GB, CPU 3%\n" in output.text
    assert "[CPU를 많이 쓰는 프로그램]\n1. game.exe: 메모리 2.0GB, CPU 180%" in output.text


async def test_status_tool_lists_programs_only_when_asked_about_them(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = SystemStatusTool(host=control, overview=_FakeGpuReader(None))

    # 그냥 상태를 물으면 프로그램 이름을 붙이지 않아 답이 길어지지 않습니다.
    plain = await _status_output(tool, agent, {})
    assert "많이 쓰는 프로그램" not in plain.text
    assert "chrome.exe" not in plain.text

    # 왜 느린지, 무엇이 많이 쓰는지 물으면 모델이 비워도 세 개까지 붙입니다.
    assert tool.fit_to_request({}, "PC 상태 알려 줘") == {}
    assert tool.fit_to_request({}, "컴퓨터가 왜 이렇게 느려?") == {"process_limit": 3}
    assert tool.fit_to_request({"process_limit": 5}, "뭐가 메모리 많이 써?") == {"process_limit": 5}


@pytest.mark.parametrize(
    "reader",
    [_FakeGpuReader(None), _FakeGpuReader(error=RuntimeError("DB에 닿지 못함"))],
    ids=["재지 못함", "읽다가 오류"],
)
async def test_status_tool_still_answers_when_the_gpu_is_unknown(
    control: HostControlService, agent: FakeAgentLink, reader: _FakeGpuReader
) -> None:
    tool = SystemStatusTool(host=control, overview=reader)

    output = await _status_output(tool, agent, {"process_limit": 5})

    # GPU를 모른다고 적고, 나머지 상태는 그대로 답합니다. 값을 지어내지 않습니다.
    assert "GPU 메모리: 확인하지 못했습니다" in output.text
    assert "메모리: 전체 32.0GB 가운데 12.0GB 사용(38%)\n" in output.text


async def test_status_tool_says_why_when_the_agent_is_away(control: HostControlService) -> None:
    tool = SystemStatusTool(host=control, overview=_FakeGpuReader())

    with pytest.raises(
        ToolError, match=r"PC의 상태를 읽지 못했습니다\. PC를 다루는 호스트 에이전트가"
    ):
        await tool.run({}, _CONTEXT)
