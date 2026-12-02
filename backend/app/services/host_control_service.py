"""
@file host_control_service.py
@description service 계층(SVC-HOST) — 호스트 에이전트에 PC 제어와 조회 명령을 보내고 결과를 기다립니다(IF-03).
@module backend.app.services.host_control_service

내장 도구는 호스트 에이전트에 직접 닿지 않고 이 서비스를 거칩니다. 권한 등급의 판정과 승인은
도구 게이트웨이가 이 서비스를 부르기 전에 마칩니다.
"""

import asyncio
import contextlib
import logging

from pydantic import BaseModel, ValidationError

from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from shared.protocol.envelope import Envelope
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_CANCEL,
    KIND_CONTROL_REQUEST,
    KIND_CONTROL_RESULT,
    ControlCancel,
    ControlErrorCode,
    ControlRequest,
    ControlResult,
)

logger = logging.getLogger(__name__)

# 호스트 에이전트가 시간 제한을 넘겼다고 답할 시간을 주려고, 백엔드는 이만큼 더 기다립니다(초).
_REPLY_MARGIN_SECONDS = 2.0

_UNAVAILABLE = "PC를 다루는 호스트 에이전트가 붙어 있지 않습니다."
_DISCONNECTED = "호스트 에이전트와의 연결이 끊겨 결과를 받지 못했습니다."
_NO_REPLY = "호스트 에이전트가 시간 안에 답하지 않았습니다."
_BAD_RESULT = "호스트 에이전트가 돌려준 결과의 모양이 올바르지 않습니다."
_NO_DETAIL = "까닭을 알 수 없습니다."


class HostControlError(Exception):
    """호스트 에이전트에 시킨 명령을 하지 못했을 때의 오류."""

    def __init__(self, detail: str) -> None:
        """
        @param detail: 사람이 읽는 까닭
        """
        super().__init__(detail)
        self.detail = detail


class HostUnavailableError(HostControlError):
    """호스트 에이전트가 붙어 있지 않거나, 명령을 받을 수 없거나, 도중에 끊겼을 때의 오류."""


class HostCommandFailedError(HostControlError):
    """호스트 에이전트가 명령을 하지 못했다고 답했을 때의 오류."""

    def __init__(self, code: ControlErrorCode, detail: str) -> None:
        """
        @param code: 까닭의 종류
        @param detail: 사람이 읽는 까닭
        """
        super().__init__(detail)
        self.code = code


class HostControlService:
    """호스트 에이전트에 명령을 보내는 서비스."""

    def __init__(self, *, host: HostConnectionService) -> None:
        """
        @param host: 호스트 에이전트 연결 서비스
        """
        self._host = host
        self._pending: dict[str, asyncio.Future[ControlResult]] = {}
        host.router.register(KIND_CONTROL_RESULT, ControlResult, self._on_result)
        host.add_connection_listener(self._on_connection_change)

    @property
    def is_available(self) -> bool:
        """명령을 받을 수 있는 호스트 에이전트가 붙어 있는지."""
        return self._host.has_capability(CAPABILITY_CONTROL)

    async def run[ResultT: BaseModel](
        self,
        command: str,
        arguments: BaseModel,
        result_model: type[ResultT],
        *,
        timeout_seconds: float,
    ) -> ResultT:
        """
        명령 하나를 호스트 에이전트에 시키고 결과를 받습니다.

        @param command: 명령 이름(`shared.protocol.host_control`의 COMMAND_ 값)
        @param arguments: 명령의 인자
        @param result_model: 결과를 검증할 모델
        @param timeout_seconds: 호스트 에이전트가 명령을 끝내야 하는 시간
        @returns: 검증한 결과
        @raises HostUnavailableError: 호스트 에이전트가 없거나 도중에 끊겼을 때
        @raises HostCommandFailedError: 호스트 에이전트가 하지 못했다고 답했거나 답이 없을 때
        """
        if not self.is_available:
            raise HostUnavailableError(_UNAVAILABLE)

        # 1) 답을 받을 자리를 먼저 만들고 요청을 보냅니다. 답이 먼저 와도 놓치지 않습니다.
        request = ControlRequest(
            command=command,
            arguments=arguments.model_dump(mode="json"),
            timeout_seconds=timeout_seconds,
        )
        envelope = Envelope.wrap(KIND_CONTROL_REQUEST, request)
        reply: asyncio.Future[ControlResult] = asyncio.get_running_loop().create_future()
        self._pending[envelope.id] = reply
        try:
            if not await self._host.send_envelope(envelope):
                raise HostUnavailableError(_UNAVAILABLE)
            result = await self._wait(envelope.id, reply, timeout_seconds)
        finally:
            self._pending.pop(envelope.id, None)

        # 2) 결과를 확인합니다.
        if not result.ok:
            code = result.error_code or ControlErrorCode.FAILED
            raise HostCommandFailedError(code, result.error_detail or _NO_DETAIL)
        try:
            return result_model.model_validate(result.data)
        except ValidationError as error:
            logger.warning("호스트 에이전트의 결과가 규약과 다릅니다: %s", command)
            raise HostCommandFailedError(ControlErrorCode.FAILED, _BAD_RESULT) from error

    async def _wait(
        self, request_id: str, reply: asyncio.Future[ControlResult], timeout_seconds: float
    ) -> ControlResult:
        """답을 기다립니다. 기다리다 그만두게 되면 호스트 에이전트에도 그만두라고 알립니다."""
        try:
            async with asyncio.timeout(timeout_seconds + _REPLY_MARGIN_SECONDS):
                return await reply
        except TimeoutError as error:
            await self._cancel(request_id)
            raise HostCommandFailedError(ControlErrorCode.TIMED_OUT, _NO_REPLY) from error
        except asyncio.CancelledError:
            # 사용자가 멈추라고 했거나 턴이 끝난 경우입니다(AG-03).
            with contextlib.suppress(Exception):
                await asyncio.shield(self._cancel(request_id))
            raise

    async def _cancel(self, request_id: str) -> None:
        await self._host.send(KIND_CONTROL_CANCEL, ControlCancel(request_id=request_id))

    async def _on_result(
        self, payload: ControlResult, envelope: Envelope, _connection: HostConnection
    ) -> None:
        """결과를 기다리는 쪽에 넘깁니다. 기다리는 쪽이 없으면(이미 그만둠) 버립니다."""
        reply = self._pending.get(envelope.reply_to or "")
        if reply is None or reply.done():
            return
        reply.set_result(payload)

    def _on_connection_change(self, is_connected: bool) -> None:
        """호스트 에이전트가 떨어지면, 답을 기다리던 명령을 모두 실패로 끝냅니다."""
        if is_connected:
            return
        for reply in self._pending.values():
            if not reply.done():
                reply.set_exception(HostUnavailableError(_DISCONNECTED))
