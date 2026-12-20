"""
@file command_executor.py
@description PC 제어와 조회(HST-CTL-01) — 백엔드가 보낸 명령을 확인하고, 맡은 처리기에 나눠 주고, 결과를 답합니다.
@module agent.control.command_executor

명령은 받는 대로 따로 돌립니다. 오래 걸리는 명령이 연결의 수신을 붙잡지 않고, 도는 중에 그만두라는 요청을 받을 수 있습니다.
권한 등급의 판정과 승인은 백엔드가 이미 마쳤으므로 여기서는 묻지 않습니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from agent.control.ports import ControlError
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

logger = logging.getLogger(__name__)

_UNSUPPORTED = "이 PC의 호스트 에이전트가 할 수 없는 명령입니다: {command}"
_INVALID = "명령의 인자가 올바르지 않습니다: {command}"
_TIMED_OUT = "시간 안에 끝내지 못해 그만두었습니다."
_CANCELLED = "그만두라는 요청을 받아 멈췄습니다."
_FAILED = "명령을 수행하다 오류가 났습니다."


type SendResult = Callable[[str, BaseModel, str], Awaitable[None]]
type CommandHandler = Callable[[BaseModel], Awaitable[BaseModel]]


@dataclass(frozen=True)
class _Registration:
    """명령 하나에 묶인 인자 모델과 처리기."""

    arguments_model: type[BaseModel]
    handler: CommandHandler


def _failure(code: ControlErrorCode, detail: str) -> ControlResult:
    return ControlResult(ok=False, error_code=code, error_detail=detail)


class CommandExecutor:
    """명령 실행기. 명령 이름마다 처리기를 등록해 두고 요청을 나눠 줍니다."""

    def __init__(self, send: SendResult) -> None:
        """
        @param send: 결과를 백엔드로 보내는 함수(메시지 종류, 내용, 답하는 요청의 식별 값)
        """
        self._send = send
        self._registrations: dict[str, _Registration] = {}
        self._running: dict[str, asyncio.Task[None]] = {}
        self._cancel_requested: set[str] = set()

    def register[ArgumentsT: BaseModel](
        self,
        command: str,
        arguments_model: type[ArgumentsT],
        handler: Callable[[ArgumentsT], Awaitable[BaseModel]],
    ) -> None:
        """
        명령에 처리기를 등록합니다.

        @param command: 명령 이름(`shared.protocol.host_control`의 COMMAND_ 값)
        @param arguments_model: 인자를 검증할 모델
        @param handler: 검증한 인자를 받아 결과 모델을 돌려주는 처리기
        @raises ValueError: 같은 명령을 두 번 등록할 때
        """
        if command in self._registrations:
            raise ValueError(f"이미 등록된 명령입니다: {command}")
        self._registrations[command] = _Registration(arguments_model, handler)  # type: ignore[arg-type]

    def attach[ChannelT](self, router: MessageRouter[ChannelT]) -> None:
        """
        연결의 수신 등록부에 명령 요청과 그만두기 요청의 처리기를 겁니다.

        @param router: 백엔드 연결의 수신 등록부
        """

        async def on_request(
            payload: ControlRequest, envelope: Envelope, _channel: ChannelT
        ) -> None:
            self._start(envelope.id, payload)

        async def on_cancel(
            payload: ControlCancel, _envelope: Envelope, _channel: ChannelT
        ) -> None:
            self._cancel(payload.request_id)

        router.register(KIND_CONTROL_REQUEST, ControlRequest, on_request)
        router.register(KIND_CONTROL_CANCEL, ControlCancel, on_cancel)

    async def aclose(self) -> None:
        """돌고 있는 명령을 모두 그만두게 하고 끝나기를 기다립니다. 결과는 보내지 않습니다."""
        running = list(self._running.values())
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)

    def _start(self, request_id: str, request: ControlRequest) -> None:
        """명령 하나를 따로 돌리기 시작합니다."""
        task = asyncio.create_task(self._run(request_id, request))
        self._running[request_id] = task
        task.add_done_callback(lambda _task: self._forget(request_id))

    def _forget(self, request_id: str) -> None:
        self._running.pop(request_id, None)
        self._cancel_requested.discard(request_id)

    def _cancel(self, request_id: str) -> None:
        """돌고 있는 명령을 그만두게 합니다. 이미 끝났으면 아무 일도 하지 않습니다."""
        task = self._running.get(request_id)
        if task is None:
            return
        self._cancel_requested.add(request_id)
        task.cancel()

    async def _run(self, request_id: str, request: ControlRequest) -> None:
        """명령을 수행하고 결과를 답합니다."""
        try:
            result = await self._perform(request)
        except asyncio.CancelledError:
            # 백엔드가 그만두라고 한 것이면 멈췄다고 답합니다. 에이전트가 끝나는 중이면 그대로 끝냅니다.
            if request_id not in self._cancel_requested:
                raise
            result = _failure(ControlErrorCode.CANCELLED, _CANCELLED)
        try:
            await self._send(KIND_CONTROL_RESULT, result, request_id)
        except LinkClosedError:
            logger.info("연결이 끊겨 명령의 결과를 보내지 못했습니다: %s", request.command)

    async def _perform(self, request: ControlRequest) -> ControlResult:
        """명령을 확인하고 처리기를 불러 결과를 만듭니다. 실패도 결과로 돌려줍니다."""
        # 1) 등록된 명령인지 봅니다.
        registration = self._registrations.get(request.command)
        if registration is None:
            detail = _UNSUPPORTED.format(command=request.command)
            return _failure(ControlErrorCode.UNSUPPORTED, detail)

        # 2) 인자를 검증합니다.
        try:
            arguments = registration.arguments_model.model_validate(request.arguments)
        except ValidationError:
            detail = _INVALID.format(command=request.command)
            return _failure(ControlErrorCode.INVALID_ARGUMENTS, detail)

        # 3) 시간 제한 안에서 수행합니다.
        try:
            async with asyncio.timeout(request.timeout_seconds):
                data = await registration.handler(arguments)
        except TimeoutError:
            logger.info("명령이 시간 안에 끝나지 않았습니다: %s", request.command)
            return _failure(ControlErrorCode.TIMED_OUT, _TIMED_OUT)
        except ControlError as error:
            # 실패의 까닭(창 제목이나 경로가 들 수 있음)은 백엔드에만 보내고, 로그에는 명령과 코드만 남깁니다.
            logger.info("명령이 실패로 끝났습니다: %s (%s)", request.command, error.code.value)
            return _failure(error.code, error.detail)
        except Exception:
            # 까닭은 이 PC의 로그에 남기고, 백엔드에는 내부 정보를 보내지 않습니다.
            logger.exception("명령을 수행하다 오류가 났습니다: %s", request.command)
            return _failure(ControlErrorCode.FAILED, _FAILED)
        return ControlResult(ok=True, data=data.model_dump(mode="json"))
