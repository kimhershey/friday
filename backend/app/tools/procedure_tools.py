"""
@file procedure_tools.py
@description 내장 도구(SVC-BLT) — 자주 쓰는 여러 단계 작업을 이름을 붙여 저장하고, 보고, 실행하고, 지우는 도구입니다(AG-07).
@module backend.app.tools.procedure_tools

실행 도구는 저장된 단계를 모델에 돌려주기만 합니다. 단계는 모델이 평소의 도구로 하나씩 수행하므로,
단계마다 등급을 매기고 승인이 필요한 동작은 그때 승인을 받습니다.
보기와 실행은 조회(0등급), 저장과 지우기는 가벼운 변경(1등급), 있던 절차의 단계 바꾸기는 승인(2등급)입니다.
"""

from dataclasses import replace
from typing import Any

from backend.app.core.errors import ApiError
from backend.app.schemas.procedures import ProcedureView
from backend.app.services.procedure_service import CODE_DUPLICATE, ProcedureService
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.procedures import (
    MAX_PROCEDURE_NAME_CHARACTERS,
    MAX_PROCEDURE_STEP_CHARACTERS,
    MAX_PROCEDURE_STEPS,
    clean_procedure_name,
    clean_procedure_steps,
)
from shared.domain.tools import PermissionGrade, ToolGroup

# 도구 설명에 싣는 절차 이름의 최대 수. 넘는 것은 수만 알립니다.
_MAX_LISTED_NAMES = 20
_NAME_SEPARATOR = ", "

_RUN_DESCRIPTION = (
    "사용자가 이름을 붙여 저장해 둔 절차를 꺼내 실행합니다. 사용자가 절차의 이름만 말하거나('퇴근 모드'), "
    "그 절차를 해 달라고 하면('퇴근 모드 실행해 줘') 씁니다. 결과로 받은 단계를 적힌 차례대로, "
    "평소에 쓰는 도구로 하나씩 수행합니다. "
)
_SAVED_NAMES = "지금 저장된 절차: {names}."
_MORE_NAMES = "지금 저장된 절차: {names} 외 {count}개."
_NO_SAVED_NAMES = "지금 저장된 절차는 없습니다."

_STEP_LINE = "{order}) {step}"
_RUN_HEADING = "[저장된 절차: {name}] 사용자가 저장해 둔 절차입니다. 아래 {count}단계를 적힌 차례대로 지금 수행합니다."
_RUN_RULES = (
    "단계마다 평소에 쓰는 도구로 수행하고, 승인이 필요한 동작은 평소처럼 승인을 받습니다. "
    "한 단계가 안 되면 거기서 멈추고 어디까지 했는지 알립니다. 다 끝나면 한 일을 짧게 알립니다."
)
_RUN_SUMMARY = "{name} ({count}단계)"
_SHOW_HEADING = "[저장된 절차: {name}] {count}단계. 보여 주기만 하고 수행하지 않습니다."
_LIST_HEADING = "저장된 절차 {count}개:"
_LIST_LINE = "- {name} ({count}단계)"
_NOTHING_SAVED = "저장된 절차가 없습니다."
_LIST_SUMMARY = "{count}개"
_SAVED = "'{name}' 절차를 {count}단계로 저장했습니다. 다음부터 이름을 말하면 실행합니다."
_SAVE_SUMMARY = "{name} ({count}단계)"
_SAVE_IMPACT = "{count}단계를 '{name}'(이)라는 이름으로 저장합니다. 작업 창의 저장된 절차 탭에서 지울 수 있습니다."
_REPLACE_REASON = "이미 저장된 절차의 단계를 새것으로 바꿉니다."
_ALREADY_SAVED = (
    "같은 이름의 절차가 이미 있습니다. 단계를 바꾸려면 사용자에게 바꿔도 되는지 물은 뒤 "
    "replace를 true로 주어 다시 부릅니다. 따로 두려면 다른 이름을 씁니다."
)
_DELETED = "'{name}' 절차를 지웠습니다."
_DELETE_IMPACT = "저장해 둔 {count}단계가 지워집니다. 다시 쓰려면 새로 저장해야 합니다."
_NO_NAME = "절차의 이름(name)을 적어야 합니다."
_NO_STEPS = "절차의 단계(steps)를 하나 이상 적어야 합니다."

_NAME_PARAMETER: dict[str, Any] = {
    "type": "string",
    "description": "절차의 이름(예: '퇴근 모드')",
    "minLength": 1,
    "maxLength": MAX_PROCEDURE_NAME_CHARACTERS,
}


def _numbered(steps: list[str]) -> str:
    return "\n".join(
        _STEP_LINE.format(order=order, step=step) for order, step in enumerate(steps, start=1)
    )


def _name(arguments: dict[str, Any]) -> str:
    """
    인자에서 절차의 이름을 꺼냅니다.

    @raises ToolError: 이름이 비었을 때
    """
    name = clean_procedure_name(str(arguments.get("name") or ""))
    if not name:
        raise ToolError(_NO_NAME)
    return name


def _steps(arguments: dict[str, Any]) -> list[str]:
    """
    인자에서 단계를 꺼냅니다.

    @raises ToolError: 단계가 없을 때
    """
    raw = arguments.get("steps")
    steps = clean_procedure_steps([str(step) for step in raw]) if isinstance(raw, list) else []
    if not steps:
        raise ToolError(_NO_STEPS)
    return steps


def describe_saved_names(names: tuple[str, ...]) -> str:
    """
    저장된 절차의 이름을 도구 설명에 실을 한 문장으로 적습니다.

    @param names: 저장된 절차의 이름
    """
    if not names:
        return _NO_SAVED_NAMES
    listed = _NAME_SEPARATOR.join(names[:_MAX_LISTED_NAMES])
    more = len(names) - _MAX_LISTED_NAMES
    if more > 0:
        return _MORE_NAMES.format(names=listed, count=more)
    return _SAVED_NAMES.format(names=listed)


class RunProcedureTool(Tool):
    """저장한 절차를 꺼내 실행하게 하는 도구. 저장된 이름을 설명에 실어 모델이 이름만 듣고도 알아보게 합니다."""

    def __init__(self, *, procedures: ProcedureService) -> None:
        """
        @param procedures: 저장한 절차의 서비스
        """
        self._procedures = procedures
        self._base = ToolSpec(
            name="run_procedure",
            title="저장한 절차 실행",
            description=_RUN_DESCRIPTION + _NO_SAVED_NAMES,
            parameters={
                "type": "object",
                "properties": {"name": _NAME_PARAMETER},
                "required": ["name"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.PROCEDURES,
            unattended_allowed=True,
        )
        self._described_names: tuple[str, ...] = ()
        self._spec = self._base

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목. 저장된 절차의 이름이 바뀌었으면 설명을 새로 씁니다."""
        names = self._procedures.names
        if names != self._described_names:
            description = _RUN_DESCRIPTION + describe_saved_names(names)
            self._spec = replace(self._base, description=description)
            self._described_names = names
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """절차를 꺼내 실행했다고 적고, 수행할 단계를 돌려줍니다."""
        try:
            procedure = await self._procedures.start_run(_name(arguments))
        except ApiError as error:
            raise ToolError(error.detail) from error
        count = len(procedure.steps)
        lines = [
            _RUN_HEADING.format(name=procedure.name, count=count),
            _numbered(procedure.steps),
            _RUN_RULES,
        ]
        return ToolOutput(
            text="\n".join(lines), summary=_RUN_SUMMARY.format(name=procedure.name, count=count)
        )


class GetProceduresTool(Tool):
    """저장한 절차의 목록이나 한 절차의 단계를 보는 도구."""

    def __init__(self, *, procedures: ProcedureService) -> None:
        """
        @param procedures: 저장한 절차의 서비스
        """
        self._procedures = procedures
        self._spec = ToolSpec(
            name="get_procedures",
            title="저장한 절차 보기",
            description=(
                "저장해 둔 절차를 봅니다. name을 비우면 절차의 목록을, 적으면 그 절차의 단계를 알려 줍니다. "
                "'어떤 절차가 있어?', '퇴근 모드에 뭐가 들어 있어?'처럼 물을 때 씁니다. 수행하지는 않습니다."
            ),
            parameters={
                "type": "object",
                "properties": {"name": {**_NAME_PARAMETER, "minLength": 0}},
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.PROCEDURES,
            unattended_allowed=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """이름이 없으면 목록을, 있으면 그 절차의 단계를 돌려줍니다."""
        name = clean_procedure_name(str(arguments.get("name") or ""))

        # 1) 이름이 없으면 목록을 알려 줍니다.
        if not name:
            items = (await self._procedures.list_procedures()).items
            if not items:
                return ToolOutput(text=_NOTHING_SAVED, summary=_LIST_SUMMARY.format(count=0))
            lines = [_LIST_HEADING.format(count=len(items))]
            lines.extend(_LIST_LINE.format(name=item.name, count=len(item.steps)) for item in items)
            return ToolOutput(text="\n".join(lines), summary=_LIST_SUMMARY.format(count=len(items)))

        # 2) 이름이 있으면 그 절차의 단계를 알려 줍니다.
        try:
            procedure = await self._procedures.find(name)
        except ApiError as error:
            raise ToolError(error.detail) from error
        count = len(procedure.steps)
        heading = _SHOW_HEADING.format(name=procedure.name, count=count)
        return ToolOutput(
            text=f"{heading}\n{_numbered(procedure.steps)}",
            summary=_RUN_SUMMARY.format(name=procedure.name, count=count),
        )


class SaveProcedureTool(Tool):
    """여러 단계 작업을 이름을 붙여 저장하는 도구."""

    def __init__(self, *, procedures: ProcedureService) -> None:
        """
        @param procedures: 저장한 절차의 서비스
        """
        self._procedures = procedures
        self._spec = ToolSpec(
            name="save_procedure",
            title="절차 저장",
            description=(
                "자주 하는 여러 단계 작업을 이름을 붙여 저장합니다. 사용자가 '이걸 퇴근 모드로 저장해 줘', "
                "'방금 한 일을 절차로 저장해 줘'처럼 시킬 때만 씁니다. steps에는 단계를 차례대로, "
                "단계마다 무엇을 하는지 한 문장으로, 나중에 그 문장만 읽어도 수행할 수 있게 적습니다"
                "(예: '크롬을 닫는다'). 비밀번호 같은 비밀 값은 넣지 않습니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": _NAME_PARAMETER,
                    "steps": {
                        "type": "array",
                        "description": "차례대로 수행할 단계. 단계마다 한 문장",
                        "items": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": MAX_PROCEDURE_STEP_CHARACTERS,
                        },
                        "minItems": 1,
                        "maxItems": MAX_PROCEDURE_STEPS,
                    },
                    "replace": {
                        "type": "boolean",
                        "description": "같은 이름의 절차가 있을 때 단계를 새것으로 바꿀지. 사용자가 바꾸라고 했을 때만 true",
                    },
                },
                "required": ["name", "steps"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.PROCEDURES,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """있던 절차의 단계를 바꾸는 일은 승인을 받게 올립니다."""
        if arguments.get("replace") is True:
            return GradeRaise(grade=PermissionGrade.REVERSIBLE, reason=_REPLACE_REASON)
        return None

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 어떤 이름으로 저장하려는지 요약합니다. 단계는 그대로 보여 줍니다."""
        name, steps = _name(arguments), _steps(arguments)
        return ActionSummary(
            title=self._spec.title,
            target=name,
            impact=_SAVE_IMPACT.format(count=len(steps), name=name),
            detail=_numbered(steps),
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """절차를 저장합니다. 같은 이름이 있으면 바꾸라고 했을 때만 바꿉니다."""
        name, steps = _name(arguments), _steps(arguments)
        try:
            saved = await self._procedures.save(
                name, steps, replace=arguments.get("replace") is True
            )
        except ApiError as error:
            if error.code == CODE_DUPLICATE:
                raise ToolError(_ALREADY_SAVED) from error
            raise ToolError(error.detail) from error
        count = len(saved.steps)
        return ToolOutput(
            text=_SAVED.format(name=saved.name, count=count),
            summary=_SAVE_SUMMARY.format(name=saved.name, count=count),
        )


class DeleteProcedureTool(Tool):
    """저장한 절차를 지우는 도구."""

    def __init__(self, *, procedures: ProcedureService) -> None:
        """
        @param procedures: 저장한 절차의 서비스
        """
        self._procedures = procedures
        self._spec = ToolSpec(
            name="delete_procedure",
            title="저장한 절차 지우기",
            description="저장해 둔 절차 하나를 지웁니다. 사용자가 그 절차를 지워 달라고 했을 때만 씁니다.",
            parameters={
                "type": "object",
                "properties": {"name": _NAME_PARAMETER},
                "required": ["name"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.PROCEDURES,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _found(self, arguments: dict[str, Any]) -> ProcedureView:
        """
        지울 절차를 찾습니다.

        @raises ToolError: 맞는 절차가 없거나 하나로 좁혀지지 않을 때
        """
        try:
            return await self._procedures.find(_name(arguments))
        except ApiError as error:
            raise ToolError(error.detail) from error

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 절차를 지우려는지 요약합니다."""
        procedure = await self._found(arguments)
        return ActionSummary(
            title=self._spec.title,
            target=procedure.name,
            impact=_DELETE_IMPACT.format(count=len(procedure.steps)),
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """절차를 지웁니다."""
        try:
            deleted = await self._procedures.delete_by_name(_name(arguments))
        except ApiError as error:
            raise ToolError(error.detail) from error
        return ToolOutput(text=_DELETED.format(name=deleted.name), summary=deleted.name)
