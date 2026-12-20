"""
@file test_command_executor.py
@description 명령 실행기(HST-CTL-01)가 명령을 확인하고, 나눠 주고, 결과와 실패를 답하는지 확인합니다.
@module agent.tests.test_command_executor
"""

import asyncio
import logging

import pytest
from pydantic import BaseModel

from agent.control.command_executor import CommandExecutor
from agent.control.ports import ControlError
from agent.control.psutil_system_probe import PsutilSystemProbe
from agent.link.ports import LinkClosedError
from shared.protocol.envelope import Envelope
from shared.protocol.host_control import (
    KIND_CONTROL_CANCEL,
    KIND_CONTROL_REQUEST,
    KIND_CONTROL_RESULT,
    ControlCancel,
    ControlErrorCode,
    ControlRequest,
    ControlResult,
)
from shared.protocol.router import MessageRouter

_WAIT_SECONDS = 2.0


class _Arguments(BaseModel):
    text: str


class _Echo(BaseModel):
    said: str


class _Backend:
    """백엔드 노릇을 하는 시험용 연결. 명령을 보내고 결과를 모읍니다."""

    def __init__(self) -> None:
        self.router: MessageRouter[None] = MessageRouter()
        self.results: asyncio.Queue[tuple[str, ControlResult]] = asyncio.Queue()
        self.is_closed = False

    async def send(self, kind: str, payload: BaseModel, reply_to: str) -> None:
        if self.is_closed:
            raise LinkClosedError
        assert kind == KIND_CONTROL_RESULT
        assert isinstance(payload, ControlResult)
        self.results.put_nowait((reply_to, payload))

    async def ask(
        self, command: str, arguments: dict[str, object], timeout_seconds: float = 5.0
    ) -> str:
        """명령 하나를 보내고 그 요청의 식별 값을 돌려줍니다."""
        request = ControlRequest(
            command=command, arguments=arguments, timeout_seconds=timeout_seconds
        )
        envelope = Envelope.wrap(KIND_CONTROL_REQUEST, request)
        await self.router.dispatch(envelope, None)
        return envelope.id

    async def cancel(self, request_id: str) -> None:
        envelope = Envelope.wrap(KIND_CONTROL_CANCEL, ControlCancel(request_id=request_id))
        await self.router.dispatch(envelope, None)

    async def result(self) -> tuple[str, ControlResult]:
        return await asyncio.wait_for(self.results.get(), _WAIT_SECONDS)


@pytest.fixture
def backend() -> _Backend:
    return _Backend()


@pytest.fixture
def executor(backend: _Backend) -> CommandExecutor:
    command_executor = CommandExecutor(backend.send)
    command_executor.attach(backend.router)
    return command_executor


async def test_command_is_run_and_answered_with_its_request_id(
    backend: _Backend, executor: CommandExecutor
) -> None:
    async def echo(arguments: _Arguments) -> _Echo:
        return _Echo(said=arguments.text)

    executor.register("test.echo", _Arguments, echo)

    request_id = await backend.ask("test.echo", {"text": "안녕"})

    assert await backend.result() == (request_id, ControlResult(ok=True, data={"said": "안녕"}))


async def test_unknown_command_is_answered_as_unsupported(
    backend: _Backend, executor: CommandExecutor
) -> None:
    await backend.ask("volume.set", {"level": 30})

    _request_id, result = await backend.result()
    assert (result.ok, result.error_code) == (False, ControlErrorCode.UNSUPPORTED)
    assert "volume.set" in (result.error_detail or "")


async def test_arguments_of_the_wrong_shape_never_reach_the_handler(
    backend: _Backend, executor: CommandExecutor
) -> None:
    calls: list[_Arguments] = []

    async def echo(arguments: _Arguments) -> _Echo:
        calls.append(arguments)
        return _Echo(said=arguments.text)

    executor.register("test.echo", _Arguments, echo)

    await backend.ask("test.echo", {"text": ["글이 아님"]})

    _request_id, result = await backend.result()
    assert result.error_code is ControlErrorCode.INVALID_ARGUMENTS
    assert calls == []


async def test_reason_given_by_the_handler_is_passed_on(
    backend: _Backend, executor: CommandExecutor, caplog: pytest.LogCaptureFixture
) -> None:
    async def refuse(_arguments: _Arguments) -> _Echo:
        raise ControlError(ControlErrorCode.FAILED, "그런 파일이 없습니다.")

    executor.register("test.refuse", _Arguments, refuse)

    with caplog.at_level(logging.INFO):
        await backend.ask("test.refuse", {"text": "a"})
        _request_id, result = await backend.result()

    assert (result.error_code, result.error_detail) == (
        ControlErrorCode.FAILED,
        "그런 파일이 없습니다.",
    )
    # 로그에는 어느 명령이 왜(코드) 실패했는지만 남기고, 까닭의 글은 남기지 않습니다.
    assert "test.refuse (failed)" in caplog.text
    assert "그런 파일이 없습니다." not in caplog.text


async def test_unexpected_error_is_reported_without_its_inner_details(
    backend: _Backend, executor: CommandExecutor
) -> None:
    async def crash(_arguments: _Arguments) -> _Echo:
        raise RuntimeError("C:\\Users\\someone\\secret.txt 를 열지 못함")

    executor.register("test.crash", _Arguments, crash)

    await backend.ask("test.crash", {"text": "a"})

    _request_id, result = await backend.result()
    assert result.error_code is ControlErrorCode.FAILED
    assert "secret" not in (result.error_detail or "")


async def test_command_that_runs_too_long_is_given_up(
    backend: _Backend, executor: CommandExecutor
) -> None:
    async def hang(_arguments: _Arguments) -> _Echo:
        await asyncio.sleep(60)
        return _Echo(said="늦음")

    executor.register("test.hang", _Arguments, hang)

    await backend.ask("test.hang", {"text": "a"}, timeout_seconds=0.05)

    _request_id, result = await backend.result()
    assert result.error_code is ControlErrorCode.TIMED_OUT


async def test_slow_command_does_not_hold_up_the_next_one(
    backend: _Backend, executor: CommandExecutor
) -> None:
    release = asyncio.Event()

    async def slow(_arguments: _Arguments) -> _Echo:
        await release.wait()
        return _Echo(said="느림")

    async def echo(arguments: _Arguments) -> _Echo:
        return _Echo(said=arguments.text)

    executor.register("test.slow", _Arguments, slow)
    executor.register("test.echo", _Arguments, echo)

    slow_id = await backend.ask("test.slow", {"text": "a"})
    fast_id = await backend.ask("test.echo", {"text": "빠름"})

    assert (await backend.result())[0] == fast_id
    release.set()
    assert (await backend.result())[0] == slow_id


async def test_running_command_stops_when_the_backend_says_so(
    backend: _Backend, executor: CommandExecutor
) -> None:
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def hang(_arguments: _Arguments) -> _Echo:
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            stopped.set()
        return _Echo(said="늦음")

    executor.register("test.hang", _Arguments, hang)
    request_id = await backend.ask("test.hang", {"text": "a"})
    await started.wait()

    await backend.cancel(request_id)

    assert await backend.result() == (
        request_id,
        ControlResult(
            ok=False,
            error_code=ControlErrorCode.CANCELLED,
            error_detail="그만두라는 요청을 받아 멈췄습니다.",
        ),
    )
    assert stopped.is_set()
    # 이미 끝난 명령을 그만두라는 요청은 아무 일도 하지 않습니다.
    await backend.cancel(request_id)
    assert backend.results.empty()


async def test_closing_stops_running_commands_without_answering(
    backend: _Backend, executor: CommandExecutor
) -> None:
    started = asyncio.Event()

    async def hang(_arguments: _Arguments) -> _Echo:
        started.set()
        await asyncio.sleep(60)
        return _Echo(said="늦음")

    executor.register("test.hang", _Arguments, hang)
    await backend.ask("test.hang", {"text": "a"})
    await started.wait()

    await executor.aclose()

    assert backend.results.empty()


async def test_result_that_cannot_be_sent_is_dropped_quietly(
    backend: _Backend, executor: CommandExecutor
) -> None:
    async def echo(arguments: _Arguments) -> _Echo:
        return _Echo(said=arguments.text)

    executor.register("test.echo", _Arguments, echo)
    backend.is_closed = True

    await backend.ask("test.echo", {"text": "a"})
    await asyncio.sleep(0.05)

    assert backend.results.empty()


def test_command_cannot_be_registered_twice(executor: CommandExecutor) -> None:
    async def echo(arguments: _Arguments) -> _Echo:
        return _Echo(said=arguments.text)

    executor.register("test.echo", _Arguments, echo)

    with pytest.raises(ValueError, match="이미 등록된 명령"):
        executor.register("test.echo", _Arguments, echo)


async def test_probe_reads_this_machine() -> None:
    status = await PsutilSystemProbe(sample_seconds=0.05).read_status(process_limit=3)

    assert 0 <= status.cpu_percent <= 100
    assert status.cpu_count >= 1
    assert 0 < status.memory_used_bytes <= status.memory_total_bytes
    assert status.process_count >= 1
    # 많이 쓰는 순서로, 정한 수까지만 알려 줍니다.
    assert 1 <= len(status.top_by_memory) <= 3
    sizes = [process.memory_bytes for process in status.top_by_memory]
    assert sizes == sorted(sizes, reverse=True)
    assert len(status.top_by_cpu) <= 3
    assert all(process.process_count >= 1 for process in status.top_by_memory)
