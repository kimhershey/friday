"""
@file mcp_connection_service.py
@description service 계층 — MCP 서버 프로세스와의 연결을 서버마다 하나씩 붙들고, 요청을 차례로 넘깁니다(EX-03).
@module backend.app.services.mcp_connection_service

서버는 처음 쓸 때 띄우고 백엔드가 내려갈 때 내립니다. 연결은 그것을 연 작업(task) 안에서만 쓰고 닫아야 하므로,
서버마다 연결을 맡는 작업을 하나 두고 요청을 줄로 넘깁니다. 연결이 끊기면 그 작업을 끝내고, 다음 요청 때 새로 띄웁니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from backend.app.ports.mcp import (
    McpCallResult,
    McpConnectionError,
    McpConnector,
    McpLaunch,
    McpServerIdentity,
    McpSession,
    McpToolDefinition,
)

logger = logging.getLogger(__name__)

_CLOSED = "서버와의 연결을 닫았습니다"
_CRASHED = "서버와의 연결을 다루다 예상하지 못한 오류가 났습니다"

_Action = Callable[[McpSession], Awaitable[Any]]


@dataclass(frozen=True)
class McpInspection:
    """
    서버를 조회한 결과.

    @param identity: 서버가 스스로 알린 정보
    @param tools: 서버가 지금 알려 준 도구 정의
    """

    identity: McpServerIdentity
    tools: tuple[McpToolDefinition, ...]


@dataclass
class _Request:
    """연결을 맡은 작업에 넘기는 요청 하나."""

    action: _Action
    future: asyncio.Future[Any]


class _Worker:
    """서버 하나의 연결을 열고, 쓰고, 닫는 일을 한 작업 안에서 합니다."""

    def __init__(self, connector: McpConnector, launch: McpLaunch) -> None:
        self.launch = launch
        self.is_connected = False
        # 더는 요청을 받지 않는지. 끊겼거나, 닫는 중이거나, 끝났을 때 True
        self.is_retired = False
        self.current: _Request | None = None
        self._connector = connector
        self._queue: asyncio.Queue[_Request] = asyncio.Queue()
        self.task = asyncio.create_task(self._serve())

    def submit(self, request: _Request) -> None:
        """요청을 줄에 넣습니다. 은퇴한 작업에는 넣지 않습니다(부르는 쪽이 먼저 확인합니다)."""
        self._queue.put_nowait(request)

    def retire(self) -> None:
        """연결을 닫고 작업을 끝냅니다. 하던 요청과 기다리던 요청은 끊김 오류로 끝납니다."""
        self.is_retired = True
        self.task.cancel()

    async def _serve(self) -> None:
        """서버를 띄우고, 요청을 차례로 처리하다, 끊기거나 닫으라는 말을 들으면 서버를 내립니다."""
        failure = McpConnectionError(_CLOSED)
        try:
            async with self._connector.open(self.launch) as session:
                self.is_connected = True
                failure = await self._handle_requests(session)
        except McpConnectionError as error:
            failure = error
        except Exception:
            # 연결을 닫다 난 오류로 백엔드가 흔들리지 않게 합니다. 내용은 서버가 낸 것일 수 있어 적지 않습니다.
            logger.warning("MCP 서버와의 연결이 예상하지 못한 오류로 끝났습니다")
            failure = McpConnectionError(_CRASHED)
        finally:
            # 여기부터는 기다리는 곳이 없어, 은퇴 표시와 줄 비우기 사이에 새 요청이 끼어들지 못합니다.
            self.is_connected = False
            self.is_retired = True
            self._fail_pending(failure)

    async def _handle_requests(self, session: McpSession) -> McpConnectionError:
        """
        요청을 하나씩 처리합니다.

        @returns 연결이 끊겨 그만둘 때의 오류. 이 뒤로 기다리던 요청은 이 오류로 끝납니다.
        """
        while True:
            request = await self._queue.get()
            # 부른 쪽이 기다리다 그만둔 요청은 건너뜁니다.
            if request.future.done():
                continue
            # 하는 중인 요청을 적어 둡니다. 작업이 취소되면 마무리에서 이 요청을 오류로 끝냅니다.
            self.current = request
            try:
                result = await request.action(session)
            except McpConnectionError as error:
                # 끊긴 연결은 다시 쓰지 않습니다. 부른 쪽에는 서버가 내려가기를 기다리지 않고 바로 알립니다.
                _fail(request, error)
                return error
            except Exception as error:
                logger.warning("MCP 요청을 처리하다 예상하지 못한 오류가 났습니다: %s", type(error))
                _fail(request, McpConnectionError(_CRASHED))
                return McpConnectionError(_CRASHED)
            self.current = None
            if not request.future.done():
                request.future.set_result(result)

    def _fail_pending(self, failure: McpConnectionError) -> None:
        """하던 요청과 줄에 남은 요청을 모두 오류로 끝냅니다."""
        if self.current is not None:
            _fail(self.current, failure)
            self.current = None
        while not self._queue.empty():
            _fail(self._queue.get_nowait(), failure)


def _fail(request: _Request, error: McpConnectionError) -> None:
    """요청을 오류로 끝냅니다. 이미 끝난 요청은 그대로 둡니다."""
    if not request.future.done():
        request.future.set_exception(error)


class McpConnectionService:
    """MCP 서버들과의 연결을 맡는 서비스."""

    def __init__(self, connector: McpConnector) -> None:
        """
        @param connector: 서버를 띄워 붙는 어댑터
        """
        self._connector = connector
        self._workers: dict[str, _Worker] = {}
        # 닫는 중인 작업. 백엔드가 내려갈 때 끝나기를 기다립니다.
        self._closing: set[asyncio.Task[None]] = set()

    def is_connected(self, key: str) -> bool:
        """
        서버가 지금 떠서 붙어 있는지 봅니다.

        @param key: 서버를 가리키는 열쇠(서버 이름)
        """
        worker = self._workers.get(key)
        return worker is not None and worker.is_connected and not worker.is_retired

    async def inspect(self, key: str, launch: McpLaunch) -> McpInspection:
        """
        서버의 정보와 도구 목록을 지금 다시 읽습니다. 떠 있지 않으면 띄웁니다.

        붙어 있던 서버가 그사이 죽었으면 한 번만 새로 띄워 다시 읽습니다. 읽기뿐이라 두 번 해도 됩니다.

        @param key: 서버를 가리키는 열쇠(서버 이름)
        @param launch: 서버를 띄우는 방법
        @raises McpConnectionError 서버를 띄우지 못했거나 서버가 답하지 않을 때
        """
        was_connected = self.is_connected(key)
        inspection: McpInspection
        try:
            inspection = await self._submit(key, launch, _inspect)
        except McpConnectionError:
            if not was_connected:
                raise
            inspection = await self._submit(key, launch, _inspect)
        return inspection

    async def call_tool(
        self,
        key: str,
        launch: McpLaunch,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout_seconds: float,
    ) -> McpCallResult:
        """
        서버의 도구 하나를 부릅니다. 끊겨도 다시 부르지 않습니다(두 번 수행될 수 있으므로).

        @param key: 서버를 가리키는 열쇠(서버 이름)
        @param launch: 서버를 띄우는 방법
        @param name: 서버가 알려 준 도구 이름
        @param arguments: 형식 검증을 마친 인자
        @param timeout_seconds: 답을 기다리는 시간(초)
        @raises McpConnectionError 서버가 시간 안에 답하지 않거나 연결이 끊겼을 때
        """

        async def call(session: McpSession) -> McpCallResult:
            return await session.call_tool(name, arguments, timeout_seconds=timeout_seconds)

        result: McpCallResult = await self._submit(key, launch, call)
        return result

    def close(self, key: str) -> None:
        """
        서버를 내립니다. 떠 있지 않으면 아무 일도 하지 않습니다.

        @param key: 서버를 가리키는 열쇠(서버 이름)
        """
        worker = self._workers.pop(key, None)
        if worker is not None:
            self._retire(worker)

    async def aclose(self) -> None:
        """모든 서버를 내리고 끝나기를 기다립니다. 백엔드가 내려갈 때 부릅니다."""
        for key in list(self._workers):
            self.close(key)
        if self._closing:
            await asyncio.gather(*self._closing, return_exceptions=True)

    async def _submit(self, key: str, launch: McpLaunch, action: _Action) -> Any:
        """요청 하나를 서버의 작업에 넘기고 결과를 기다립니다."""
        worker = self._worker_for(key, launch)
        loop = asyncio.get_running_loop()
        request = _Request(action=action, future=loop.create_future())
        worker.submit(request)
        try:
            return await request.future
        except asyncio.CancelledError:
            # 부른 쪽이 그만두면(시간 제한, 사용자의 정지) 하던 호출도 서버와 함께 끝냅니다.
            # 줄에서 기다리던 요청이면 서버는 그대로 두고 이 요청만 버립니다.
            if worker.current is request:
                self._drop(key, worker)
            request.future.cancel()
            raise

    def _worker_for(self, key: str, launch: McpLaunch) -> _Worker:
        """서버의 작업을 내줍니다. 없거나, 끝났거나, 띄우는 방법이 바뀌었으면 새로 만듭니다."""
        worker = self._workers.get(key)
        if worker is not None and not worker.is_retired and worker.launch == launch:
            return worker
        if worker is not None:
            self._retire(worker)
        worker = _Worker(self._connector, launch)
        self._workers[key] = worker
        return worker

    def _drop(self, key: str, worker: _Worker) -> None:
        """작업을 은퇴시키고, 그 서버의 작업으로 걸려 있으면 떼어 냅니다."""
        if self._workers.get(key) is worker:
            del self._workers[key]
        self._retire(worker)

    def _retire(self, worker: _Worker) -> None:
        """작업을 끝내고, 끝날 때까지 붙들어 둡니다."""
        worker.retire()
        if worker.task.done():
            return
        self._closing.add(worker.task)
        worker.task.add_done_callback(self._closing.discard)


async def _inspect(session: McpSession) -> McpInspection:
    """서버의 정보와 도구 목록을 읽습니다."""
    tools = await session.list_tools()
    return McpInspection(identity=session.identity, tools=tuple(tools))
