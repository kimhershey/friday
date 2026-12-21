"""
@file tool_fakes.py
@description 도구 게이트웨이와 승인 테스트가 함께 쓰는 시험용 도구입니다.
@module backend.tests.tool_fakes
"""

import asyncio
from collections.abc import Callable
from typing import Any

from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    OperatedWindow,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from harness.engines.ports import (
    EngineEvent,
    Finished,
    FinishReason,
    TextDelta,
    ToolCallDelta,
)
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup

_ANY_OBJECT: dict[str, Any] = {"type": "object"}


class FakeTool(Tool):
    """
    부른 횟수와 받은 인자를 적어 두는 시험용 도구.

    @param name: 도구 이름
    @param grade: 기본 등급
    @param result: 돌려줄 글
    @param parameters: 인자의 JSON 스키마. 비우면 무엇이든 받습니다.
    @param raise_to: 인자를 보고 올릴 등급을 정하는 함수
    @param failure: 실행할 때 낼 예외
    @param hold: 넘기면 이 신호가 켜질 때까지 실행을 붙잡아 둡니다.
    @param outbound_fields: 값이 그대로 PC 밖으로 나가는 인자의 이름
    @param operated: 결과에 실을, 도구가 다룬 창
    @param sensitive: 결과에 사적인 내용이 담길 수 있는 도구인지
    @param group: 도구 묶음
    """

    def __init__(
        self,
        name: str,
        grade: PermissionGrade,
        *,
        result: str = "했습니다.",
        parameters: dict[str, Any] | None = None,
        raise_to: Callable[[dict[str, Any]], GradeRaise | None] | None = None,
        failure: Exception | None = None,
        hold: asyncio.Event | None = None,
        location: ExecutionLocation = ExecutionLocation.BACKEND,
        reads_external: bool = False,
        sends_external: bool = False,
        unattended_allowed: bool = False,
        timeout_seconds: float | None = None,
        secret_fields: frozenset[str] = frozenset(),
        outbound_fields: frozenset[str] = frozenset(),
        operated: OperatedWindow | None = None,
        sensitive: bool = False,
        group: ToolGroup = ToolGroup.LOOKUP,
    ) -> None:
        self._spec = ToolSpec(
            name=name,
            title=f"{name} 하기",
            description=f"{name} 시험용 도구",
            parameters=parameters if parameters is not None else _ANY_OBJECT,
            base_grade=grade,
            group=group,
            location=location,
            reads_external=reads_external,
            sends_external=sends_external,
            unattended_allowed=unattended_allowed,
            timeout_seconds=timeout_seconds,
            secret_fields=secret_fields,
            outbound_fields=outbound_fields,
            sensitive=sensitive,
        )
        self._result = result
        self._raise_to = raise_to
        self._failure = failure
        self._hold = hold
        self._operated = operated
        # 실행된 호출의 인자와 상황.
        self.calls: list[dict[str, Any]] = []
        self.contexts: list[ToolContext] = []
        # 실행을 시작하면 켜집니다.
        self.started = asyncio.Event()

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        return self._raise_to(arguments) if self._raise_to is not None else None

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        if arguments.get("missing"):
            raise ToolError("그런 대상이 없습니다.")
        return ActionSummary(
            title=self._spec.title,
            target=str(arguments.get("target", "대상")),
            impact="시험용 영향",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        self.calls.append(arguments)
        self.contexts.append(context)
        self.started.set()
        if self._hold is not None:
            await self._hold.wait()
        if self._failure is not None:
            raise self._failure
        return ToolOutput(text=self._result, summary="시험 결과", operated=self._operated)


def tool_call_script(name: str, arguments: str = "{}", *, say: str = "") -> list[EngineEvent]:
    """
    도구 호출 하나로 끝나는 대본을 만듭니다.

    @param name: 부를 도구의 이름
    @param arguments: 인자의 JSON 글
    @param say: 도구를 부르기 전에 하는 말
    """
    events: list[EngineEvent] = []
    if say:
        events.append(TextDelta(say))
    events.append(ToolCallDelta(index=0, id=f"call_{name}", name=name, arguments=arguments))
    events.append(Finished(reason=FinishReason.TOOL_CALLS))
    return events
