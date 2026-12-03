"""
@file mcp_server_service.py
@description service 계층 — MCP 서버 등록부: 등록, 조회, 검토와 정의 고정, 켜고 끄기, 호출 전 대조(EX-03).
@module backend.app.services.mcp_server_service

서버의 도구는 사용자가 검토해 쓰기로 하고 등급을 정한 것만 도구 등록부에 올립니다.
검토할 때 본 정의 전체(설명, 입력 형식, 출력 형식, 주석)의 해시를 고정해 두고,
부를 때마다 서버가 지금 알려 주는 정의와 대조합니다. 다르면 부르지 않고 다시 검토할 때까지 막습니다.
환경변수는 이름만 저장하고 값은 서버를 띄울 때 백엔드의 환경에서 읽습니다(규칙 8).
"""

import asyncio
import json
import logging
import os
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.errors import ApiError
from backend.app.ports.mcp import (
    McpCallResult,
    McpConnectionError,
    McpLaunch,
    McpToolDefinition,
)
from backend.app.repositories.mcp_repository import McpRepository
from backend.app.schemas.mcp import (
    McpServerCreate,
    McpServerList,
    McpServerPatch,
    McpServerReview,
    McpServerView,
    McpToolReview,
    McpToolView,
)
from backend.app.services.mcp_connection_service import McpConnectionService, McpInspection
from backend.app.services.tool_arguments import InvalidToolSchemaError, check_schema
from backend.app.services.tool_registry import DuplicateToolError, ToolRegistry
from backend.app.tools.base import ToolError
from backend.app.tools.mcp_tools import McpTool, McpToolBinding
from shared.config.settings import McpSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.tools import McpServerRow, McpToolRow
from shared.domain.mcp import (
    NAMESPACE_SEPARATOR,
    McpNameError,
    McpServerStatus,
    McpToolState,
    McpTransport,
    check_env_names,
    check_server_name,
    has_outside_reference,
    is_usable_tool_name,
    qualified_tool_name,
    split_command,
    tool_definition_hash,
)
from shared.domain.tools import ExecutionLocation, PermissionGrade
from shared.logging.redaction import register_secret

logger = logging.getLogger(__name__)

# 등록부의 열에 들어가는 글의 최대 길이.
_MAX_TOOL_NAME_CHARACTERS = 200
_MAX_TITLE_CHARACTERS = 200
_MAX_REPORTED_NAME_CHARACTERS = 200
_MAX_REPORTED_VERSION_CHARACTERS = 100
_MAX_PROTOCOL_CHARACTERS = 32
_MAX_ERROR_CHARACTERS = 500

# 사용자가 한 번이라도 검토한 도구의 상태.
_REVIEWED_STATES = frozenset(
    {McpToolState.APPROVED.value, McpToolState.EXCLUDED.value, McpToolState.CHANGED.value}
)

_MISSING_ENV = "환경변수 {name}이(가) 백엔드의 환경에 없습니다"
_TOO_MANY_TOOLS = "서버가 알려 준 도구가 {count}개로, 한도({limit}개)를 넘습니다"
_NOT_USABLE = "지금은 쓸 수 없는 도구입니다. 도구 창의 MCP 서버 탭에서 상태를 확인해야 합니다."
_CONNECT_FAILED = "MCP 서버 '{server}'에 붙지 못했습니다: {reason}"
_DEFINITION_CHANGED = (
    "서버가 알려 준 도구의 정의가 승인한 것과 달라 부르지 않았고, 이 도구를 막았습니다. "
    "도구 창의 MCP 서버 탭에서 다시 검토해야 쓸 수 있습니다."
)


class _LaunchError(Exception):
    """서버를 띄울 준비를 하지 못했을 때의 오류(넘겨줄 환경변수가 없음)."""


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "mcp_server_not_found", "그런 MCP 서버는 없습니다.")


def _invalid_review(detail: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "mcp_invalid_review", detail)


def _hash_of(definition: McpToolDefinition) -> str:
    """서버가 알려 준 정의 전체의 해시."""
    return tool_definition_hash(
        name=definition.name,
        title=definition.title,
        description=definition.description,
        input_schema=definition.input_schema,
        output_schema=definition.output_schema,
        annotations=definition.annotations,
    )


def _definition_size(definition: McpToolDefinition) -> int:
    """정의 하나의 크기(글자 수)."""
    parts = (
        definition.description or "",
        json.dumps(definition.input_schema, ensure_ascii=False),
        json.dumps(definition.output_schema, ensure_ascii=False),
        json.dumps(definition.annotations, ensure_ascii=False),
    )
    return sum(len(part) for part in parts)


def _cut(text: str | None, limit: int) -> str | None:
    """글을 열의 길이까지만 남깁니다."""
    if text is None:
        return None
    return text[:limit]


def _tool_view(server_name: str, row: McpToolRow) -> McpToolView:
    """DB의 도구를 API 모양으로 바꿉니다."""
    return McpToolView(
        name=row.name,
        qualified_name=qualified_tool_name(server_name, row.name),
        title=row.title,
        description=row.description,
        input_schema=row.input_schema,
        output_schema=row.output_schema,
        annotations=row.annotations,
        state=McpToolState(row.state),
        grade=PermissionGrade(row.grade) if row.grade is not None else None,
        definition_hash=row.definition_hash,
    )


class McpServerService:
    """
    MCP 서버 등록부 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param connections: 서버 프로세스와의 연결을 맡는 서비스
    @param registry: 도구 등록부. 승인한 도구만 올립니다.
    @param settings: MCP 연동의 한도와 위치
    @param tool_timeout_seconds: 도구 하나의 답을 기다리는 시간(초)
    @param environment: 서버에 넘겨줄 값을 읽는 환경. 비우면 백엔드의 환경변수
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        connections: McpConnectionService,
        registry: ToolRegistry,
        settings: McpSettings,
        tool_timeout_seconds: float,
        environment: Mapping[str, str] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._connections = connections
        self._registry = registry
        self._settings = settings
        self._tool_timeout = tool_timeout_seconds
        self._environment = environment if environment is not None else os.environ
        self._now = now
        # 등록부를 바꾸는 일은 한 번에 하나씩 합니다. 도구 등록부가 옛 상태로 덮이지 않게 합니다.
        self._lock = asyncio.Lock()

    # ── 읽기 ─────────────────────────────────────────────

    async def load(self) -> None:
        """
        등록부의 승인한 도구를 도구 등록부에 올립니다. 백엔드가 뜰 때 한 번 부릅니다.

        서버는 띄우지 않습니다. 처음 부를 때 띄웁니다. DB에 닿지 못해도 백엔드는 뜹니다.
        """
        try:
            async with self._lock:
                await self._sync_registry()
        except (SQLAlchemyError, OSError):
            logger.warning("MCP: 등록부를 읽지 못해 MCP 도구를 올리지 못했습니다(DB에 닿지 못함)")

    async def list_servers(self) -> McpServerList:
        """등록한 서버와 그 도구를 이름 순서로 내줍니다."""
        async with session_scope(self._session_factory) as session:
            repository = McpRepository(session)
            servers = await repository.list_servers()
            tools = await repository.list_all_tools()
        return McpServerList(
            items=[
                self._server_view(server, [tool for tool in tools if tool.server_id == server.id])
                for server in servers
            ]
        )

    async def _read_view(self, server_id: uuid.UUID) -> McpServerView:
        """서버 하나를 API 모양으로 읽습니다."""
        async with session_scope(self._session_factory) as session:
            repository = McpRepository(session)
            server = await repository.get_server(server_id)
            if server is None:
                raise _not_found()
            tools = await repository.list_tools(server_id)
        return self._server_view(server, tools)

    def _server_view(self, server: McpServerRow, tools: Sequence[McpToolRow]) -> McpServerView:
        """DB의 서버와 도구를 API 모양으로 바꿉니다."""
        return McpServerView(
            id=server.id,
            name=server.name,
            transport=McpTransport(server.transport),
            executable=server.command,
            arguments=list(server.arguments),
            env_names=list(server.env_names),
            uses_network=server.uses_network,
            status=McpServerStatus(server.status),
            is_connected=self._connections.is_connected(server.name),
            reported_name=server.reported_name,
            reported_version=server.reported_version,
            protocol_version=server.protocol_version,
            last_error=server.last_error,
            inspected_at=server.inspected_at,
            tools=[_tool_view(server.name, tool) for tool in tools],
        )

    # ── 등록과 조회 ──────────────────────────────────────

    async def add_server(self, body: McpServerCreate) -> McpServerView:
        """
        서버를 등록하고, 띄워서 정보와 도구 목록을 조회합니다. 도구는 검토하기 전까지 쓰지 않습니다.

        조회에 실패해도 등록은 남기고, 까닭을 서버에 적어 둡니다.

        @param body: 서버 이름, 실행 명령, 넘겨줄 환경변수의 이름, PC 밖 통신 여부
        @raises ApiError 이름이나 명령이 받아들일 수 없는 모양이거나(422), 이름이 이미 쓰이고 있을 때(409)
        """
        try:
            name = check_server_name(body.name)
            command = split_command(body.command)
            env_names = check_env_names(body.env_names)
        except McpNameError as error:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "mcp_invalid_server", str(error)
            ) from error

        async with self._lock:
            # 내장 도구의 이름과 겹치는 이름공간은 내주지 않습니다.
            if self._is_reserved(name):
                raise self._name_taken(name)
            async with session_scope(self._session_factory) as session:
                repository = McpRepository(session)
                if await repository.find_server_by_name(name) is not None:
                    raise self._name_taken(name)
                row = await repository.add_server(
                    McpServerRow(
                        name=name,
                        transport=McpTransport.STDIO.value,
                        command=command.executable,
                        arguments=list(command.arguments),
                        env_names=list(env_names),
                        uses_network=body.uses_network,
                        status=McpServerStatus.REVIEW_NEEDED.value,
                    )
                )
                server_id = row.id
            await self._inspect(server_id)
        return await self._read_view(server_id)

    def _is_reserved(self, name: str) -> bool:
        """이 이름이 내장 도구의 이름이거나 그 앞머리와 겹치는지 봅니다."""
        prefix = f"{name}{NAMESPACE_SEPARATOR}"
        for tool in self._registry.all():
            if tool.spec.location is ExecutionLocation.MCP:
                continue
            if tool.spec.name == name or tool.spec.name.startswith(prefix):
                return True
        return False

    @staticmethod
    def _name_taken(name: str) -> ApiError:
        return ApiError(
            status.HTTP_409_CONFLICT,
            "mcp_server_name_taken",
            "이미 쓰고 있는 서버 이름입니다.",
            data={"name": name},
        )

    async def inspect(self, server_id: uuid.UUID) -> McpServerView:
        """
        서버를 띄워(떠 있으면 그대로) 정보와 도구 목록을 다시 조회합니다.

        승인한 도구의 정의가 바뀌었으면 그 도구를 막습니다. 자동으로 다시 승인하지 않습니다.

        @raises ApiError 그런 서버가 없거나(404), 꺼 둔 서버일 때(409)
        """
        async with self._lock:
            await self._inspect(server_id)
        return await self._read_view(server_id)

    async def _inspect(self, server_id: uuid.UUID) -> None:
        """서버를 조회해 등록부에 반영합니다. 실패하면 까닭만 적어 둡니다. 잠금을 쥔 채로 부릅니다."""
        async with session_scope(self._session_factory) as session:
            server = await McpRepository(session).get_server(server_id)
        if server is None:
            raise _not_found()
        if server.status == McpServerStatus.DISABLED.value:
            raise ApiError(
                status.HTTP_409_CONFLICT, "mcp_server_disabled", "꺼 둔 서버는 조회하지 않습니다."
            )

        try:
            launch = self._launch(server)
            inspection = await self._connections.inspect(server.name, launch)
            self._check_tool_count(inspection)
        except (_LaunchError, McpConnectionError) as error:
            await self._note_failure(server_id, str(error))
            return
        await self._store_inspection(server_id, inspection)
        await self._sync_registry()

    def _check_tool_count(self, inspection: McpInspection) -> None:
        """도구가 한도보다 많으면 받아들이지 않습니다."""
        count = len(inspection.tools)
        limit = self._settings.max_tools_per_server
        if count > limit:
            raise McpConnectionError(_TOO_MANY_TOOLS.format(count=count, limit=limit))

    def _launch(self, server: McpServerRow) -> McpLaunch:
        """
        서버를 띄우는 방법을 만듭니다. 넘겨줄 환경변수의 값은 여기서 읽고, 로그에 남지 않게 등록합니다.

        @raises _LaunchError 넘겨줄 환경변수가 백엔드의 환경에 없을 때
        """
        environment: dict[str, str] = {}
        for name in server.env_names:
            value = self._environment.get(name)
            if value is None:
                raise _LaunchError(_MISSING_ENV.format(name=name))
            register_secret(value)
            environment[name] = value
        return McpLaunch(
            executable=server.command,
            arguments=tuple(server.arguments),
            environment=environment,
            # 서버마다 작업 폴더를 따로 줍니다.
            working_dir=self._settings.resolved_work_root / server.name,
        )

    async def _note_failure(self, server_id: uuid.UUID, reason: str) -> None:
        """조회에 실패한 까닭을 서버에 적어 둡니다."""
        async with session_scope(self._session_factory) as session:
            await McpRepository(session).update_server(
                server_id, last_error=reason[:_MAX_ERROR_CHARACTERS], inspected_at=self._now()
            )

    async def _store_inspection(self, server_id: uuid.UUID, inspection: McpInspection) -> None:
        """조회한 서버 정보와 도구 정의를 등록부에 반영합니다."""
        # 같은 이름을 두 번 알려 주면 앞의 것만 받습니다. 열에 담지 못할 만큼 긴 이름은 받지 않습니다.
        definitions: dict[str, McpToolDefinition] = {}
        for definition in inspection.tools:
            is_storable = 0 < len(definition.name) <= _MAX_TOOL_NAME_CHARACTERS
            if is_storable and definition.name not in definitions:
                definitions[definition.name] = definition

        async with session_scope(self._session_factory) as session:
            repository = McpRepository(session)
            rows = {row.name: row for row in await repository.list_tools(server_id)}

            # 서버가 더는 알려 주지 않는 도구는 지웁니다.
            gone = [row.id for name, row in rows.items() if name not in definitions]
            await repository.delete_tools(gone)

            for name, definition in definitions.items():
                existing = rows.get(name)
                fields = self._tool_fields(definition, existing)
                if existing is None:
                    await repository.add_tool(McpToolRow(server_id=server_id, name=name, **fields))
                else:
                    await repository.update_tool(existing.id, **fields)

            identity = inspection.identity
            await repository.update_server(
                server_id,
                reported_name=_cut(identity.name, _MAX_REPORTED_NAME_CHARACTERS),
                reported_version=_cut(identity.version, _MAX_REPORTED_VERSION_CHARACTERS),
                protocol_version=_cut(identity.protocol_version, _MAX_PROTOCOL_CHARACTERS),
                last_error=None,
                inspected_at=self._now(),
            )

    def _tool_fields(
        self, definition: McpToolDefinition, existing: McpToolRow | None
    ) -> dict[str, Any]:
        """
        조회한 정의로 도구의 열을 만듭니다.

        쓸 수 없는 모양이면 쓸 수 없음으로, 승인했던 정의와 달라졌으면 바뀜으로 옮깁니다.
        한 번 바뀜으로 막은 도구는 정의가 되돌아와도 다시 검토할 때까지 풀지 않습니다.
        """
        definition_hash = _hash_of(definition)
        is_usable = self._is_usable(definition)
        fields: dict[str, Any] = {
            "title": _cut(definition.title, _MAX_TITLE_CHARACTERS),
            "definition_hash": definition_hash,
        }

        # 너무 큰 정의는 담아 두지 않습니다. 설명의 앞부분만 남깁니다.
        limit = self._settings.definition_max_characters
        if _definition_size(definition) > limit:
            fields.update(
                description=(definition.description or "")[:limit],
                input_schema={},
                output_schema=None,
                annotations=None,
            )
        else:
            fields.update(
                description=definition.description or "",
                input_schema=definition.input_schema,
                output_schema=definition.output_schema,
                annotations=definition.annotations,
            )

        state = self._next_state(existing, definition_hash, is_usable=is_usable)
        if state is McpToolState.UNUSABLE:
            fields.update(approved_hash=None, grade=None)
        if state is not None:
            fields["state"] = state.value
        return fields

    @staticmethod
    def _next_state(
        existing: McpToolRow | None, definition_hash: str, *, is_usable: bool
    ) -> McpToolState | None:
        """
        조회한 정의에 따라 도구가 옮겨 갈 상태를 정합니다.

        @returns 옮겨 갈 상태. 그대로 두면 None
        """
        if not is_usable:
            return McpToolState.UNUSABLE
        if existing is None:
            return McpToolState.UNREVIEWED

        previous = McpToolState(existing.state)
        if previous is McpToolState.UNUSABLE:
            return McpToolState.UNREVIEWED
        # 승인했던 정의와 달라졌으면 다시 검토할 때까지 막습니다.
        is_approved = previous is McpToolState.APPROVED
        if is_approved and existing.approved_hash != definition_hash:
            return McpToolState.CHANGED
        return None

    def _is_usable(self, definition: McpToolDefinition) -> bool:
        """이름, 크기, 입력 형식이 도구 등록부에 올릴 수 있는 모양인지 봅니다."""
        if not is_usable_tool_name(definition.name):
            return False
        if _definition_size(definition) > self._settings.definition_max_characters:
            return False
        # 자기 밖의 스키마를 가리키면 인자를 확인하다 그 주소를 읽으러 나갈 수 있어 쓰지 않습니다.
        if has_outside_reference(definition.input_schema):
            return False
        try:
            check_schema(definition.name, definition.input_schema)
        except InvalidToolSchemaError:
            return False
        return True

    # ── 검토, 켜고 끄기, 지우기 ──────────────────────────

    async def review(self, server_id: uuid.UUID, body: McpServerReview) -> McpServerView:
        """
        도구마다 쓸지와 등급을 정하고, 검토하며 본 정의의 해시를 고정합니다.

        @param body: 검토한 도구들. 적지 않은 도구는 그대로 둡니다.
        @raises ApiError 서버나 도구가 없거나(404, 422), 등급이 0~3이 아니거나(422),
            검토하는 사이 정의가 바뀌었을 때(409)
        """
        async with self._lock:
            async with session_scope(self._session_factory) as session:
                repository = McpRepository(session)
                server = await repository.get_server(server_id)
                if server is None:
                    raise _not_found()
                rows = {row.name: row for row in await repository.list_tools(server_id)}

                # 모두 확인한 뒤에 고칩니다. 하나라도 틀리면 아무것도 고치지 않습니다.
                changes = [self._review_change(rows, item) for item in body.tools]
                for tool_id, fields in changes:
                    await repository.update_tool(tool_id, **fields)
                if server.status == McpServerStatus.REVIEW_NEEDED.value:
                    await repository.update_server(server_id, status=McpServerStatus.ENABLED.value)
            await self._sync_registry()
        return await self._read_view(server_id)

    @staticmethod
    def _review_change(
        rows: dict[str, McpToolRow], item: McpToolReview
    ) -> tuple[uuid.UUID, dict[str, Any]]:
        """검토 한 건을 확인하고, 고칠 도구와 열을 내줍니다."""
        row = rows.get(item.name)
        if row is None:
            raise _invalid_review(f"서버에 없는 도구입니다: {item.name[:80]}")
        if item.definition_hash != row.definition_hash:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "mcp_definition_changed",
                "검토하는 사이 도구의 정의가 바뀌었습니다. 다시 확인해 주세요.",
                data={"name": item.name[:80]},
            )
        if not item.use:
            return row.id, {
                "state": McpToolState.EXCLUDED.value,
                "approved_hash": None,
                "grade": None,
            }

        if row.state == McpToolState.UNUSABLE.value:
            raise _invalid_review(f"쓸 수 없는 모양의 도구입니다: {item.name[:80]}")
        # 금지 등급은 사용자가 고르는 등급이 아닙니다.
        if item.grade is None or item.grade > PermissionGrade.IRREVERSIBLE:
            raise _invalid_review(f"쓸 도구는 등급을 0~3으로 정합니다: {item.name[:80]}")
        return row.id, {
            "state": McpToolState.APPROVED.value,
            "approved_hash": row.definition_hash,
            "grade": int(item.grade),
        }

    async def update(self, server_id: uuid.UUID, body: McpServerPatch) -> McpServerView:
        """
        서버를 켜거나 끄고, PC 밖 통신 표시를 바꿉니다.

        끄면 서버 프로세스를 내리고 도구를 등록부에서 뺍니다. 켜면 다시 조회해, 꺼 둔 사이 바뀐 정의를 막습니다.

        @raises ApiError 그런 서버가 없을 때(404)
        """
        async with self._lock:
            async with session_scope(self._session_factory) as session:
                repository = McpRepository(session)
                server = await repository.get_server(server_id)
                if server is None:
                    raise _not_found()
                name = server.name
                fields: dict[str, Any] = {}
                if body.uses_network is not None:
                    fields["uses_network"] = body.uses_network
                if body.enabled is False:
                    fields["status"] = McpServerStatus.DISABLED.value
                if body.enabled is True and server.status == McpServerStatus.DISABLED.value:
                    tools = await repository.list_tools(server_id)
                    fields["status"] = self._status_when_enabled(tools).value
                if fields:
                    await repository.update_server(server_id, **fields)

            if body.enabled is False:
                self._connections.close(name)
            if body.enabled is True:
                await self._inspect(server_id)
            await self._sync_registry()
        return await self._read_view(server_id)

    @staticmethod
    def _status_when_enabled(tools: Sequence[McpToolRow]) -> McpServerStatus:
        """다시 켤 때의 상태. 한 번도 검토하지 않은 서버는 검토 필요로 돌아갑니다."""
        is_reviewed = any(tool.state in _REVIEWED_STATES for tool in tools)
        return McpServerStatus.ENABLED if is_reviewed else McpServerStatus.REVIEW_NEEDED

    async def remove(self, server_id: uuid.UUID) -> None:
        """
        서버를 등록부에서 지우고 프로세스를 내립니다. 서버의 작업 폴더는 지우지 않습니다.

        @raises ApiError 그런 서버가 없을 때(404)
        """
        async with self._lock:
            async with session_scope(self._session_factory) as session:
                repository = McpRepository(session)
                server = await repository.get_server(server_id)
                if server is None:
                    raise _not_found()
                name = server.name
                await repository.delete_server(server_id)
            self._connections.close(name)
            await self._sync_registry()

    # ── 호출 ─────────────────────────────────────────────

    async def call(
        self, server_id: uuid.UUID, tool_name: str, arguments: dict[str, Any]
    ) -> McpCallResult:
        """
        승인한 도구 하나를 부릅니다. 부르기 직전에 서버가 지금 알려 주는 정의를 승인한 것과 대조합니다.

        @param server_id: 서버의 번호
        @param tool_name: 서버가 알려 준 도구 이름
        @param arguments: 형식 검증을 마친 인자
        @raises ToolError 정의가 바뀌었거나(그 도구를 막습니다), 서버에 붙지 못했거나, 쓸 수 없는 도구일 때
        """
        async with session_scope(self._session_factory) as session:
            repository = McpRepository(session)
            server = await repository.get_server(server_id)
            tool = await repository.get_tool(server_id, tool_name)
        if server is None or tool is None:
            raise ToolError(_NOT_USABLE)
        is_enabled = server.status == McpServerStatus.ENABLED.value
        is_approved = tool.state == McpToolState.APPROVED.value and tool.approved_hash is not None
        if not is_enabled or not is_approved:
            raise ToolError(_NOT_USABLE)

        # 1. 서버가 지금 알려 주는 정의를 읽습니다. 떠 있지 않으면 띄웁니다.
        try:
            launch = self._launch(server)
            inspection = await self._connections.inspect(server.name, launch)
        except (_LaunchError, McpConnectionError) as error:
            reason = _CONNECT_FAILED.format(server=server.name, reason=error)
            raise ToolError(reason) from error

        # 2. 승인한 정의와 대조합니다. 다르거나 없어졌으면 부르지 않고 막습니다.
        current = next((item for item in inspection.tools if item.name == tool_name), None)
        if current is None or _hash_of(current) != tool.approved_hash:
            async with self._lock:
                await self._store_inspection(server_id, inspection)
                await self._sync_registry()
            logger.warning("MCP: '%s' 서버의 도구 정의가 승인한 것과 달라 막았습니다", server.name)
            raise ToolError(_DEFINITION_CHANGED)

        # 3. 부릅니다.
        try:
            return await self._connections.call_tool(
                server.name, launch, tool_name, arguments, timeout_seconds=self._tool_timeout
            )
        except McpConnectionError as error:
            raise ToolError(str(error)) from error

    # ── 도구 등록부 ──────────────────────────────────────

    async def _sync_registry(self) -> None:
        """
        도구 등록부의 MCP 도구를 등록부(DB)에 맞춥니다. 잠금을 쥔 채로 부릅니다.

        켜 둔 서버의 승인한 도구만 올립니다. 순서는 서버 이름, 도구 이름 순서로 늘 같습니다.
        """
        async with session_scope(self._session_factory) as session:
            repository = McpRepository(session)
            servers = await repository.list_servers()
            rows = await repository.list_all_tools()

        wanted: list[McpTool] = []
        for server in servers:
            if server.status != McpServerStatus.ENABLED.value:
                continue
            for row in rows:
                if row.server_id == server.id and self._is_callable(row):
                    wanted.append(self._build_tool(server, row))

        # 올라 있던 MCP 도구를 모두 빼고 다시 올립니다. 이 사이에는 기다리는 곳이 없습니다.
        for tool in self._registry.all():
            if tool.spec.location is ExecutionLocation.MCP:
                self._registry.unregister(tool.spec.name)
        for tool in wanted:
            try:
                self._registry.register(tool)
            except (DuplicateToolError, InvalidToolSchemaError, ValidationError):
                logger.warning("MCP: '%s' 도구를 등록부에 올리지 못했습니다", tool.spec.name)

    @staticmethod
    def _is_callable(row: McpToolRow) -> bool:
        """승인했고 등급이 정해진 도구인지."""
        is_approved = row.state == McpToolState.APPROVED.value and row.approved_hash is not None
        return is_approved and row.grade is not None

    def _build_tool(self, server: McpServerRow, row: McpToolRow) -> McpTool:
        """등록부의 도구 하나를 게이트웨이가 다루는 도구로 감쌉니다."""
        binding = McpToolBinding(
            server_id=server.id,
            server_name=server.name,
            tool_name=row.name,
            description=row.description,
            input_schema=row.input_schema,
            grade=PermissionGrade(row.grade if row.grade is not None else 3),
            uses_network=server.uses_network,
        )
        return McpTool(
            binding,
            caller=self,
            description_max_characters=self._settings.description_max_characters,
        )
