"""
@file base.py
@description 내장 도구(SVC-BLT) — 도구 하나가 갖춰야 할 등록 항목과 실행 약속입니다.
@module backend.app.tools.base

도구 게이트웨이(SVC-TOOL)는 이 약속만 보고 등급을 정하고, 승인을 받고, 실행합니다.
내장 도구와 MCP 도구가 같은 약속을 따르므로 등록부와 게이트웨이는 둘을 가리지 않습니다(PRE-01).
"""

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from harness.messages import SourceRef
from shared.domain.tools import (
    ExecutionLocation,
    PermissionGrade,
    RequestChannel,
    ToolCapability,
    ToolGroup,
)
from shared.protocol.host_control import ScreenRect


@dataclass(frozen=True)
class ToolSpec:
    """
    도구의 등록 항목.

    @param name: 모델이 부르는 이름
    @param title: 화면과 활동 기록에 보이는 이름
    @param description: 언제 쓰는지 모델에 알려 주는 설명
    @param parameters: 인자의 JSON 스키마
    @param base_grade: 기본 등급. 인자에 따라 올라갈 수만 있습니다.
    @param group: 도구의 묶음. 화면의 도구 창이 이 묶음으로 나눠 보입니다.
    @param location: 실제로 도는 곳
    @param unattended_allowed: 무인 실행에서 써도 되는지
    @param capabilities: 쓰는 능력(네트워크, 파일 쓰기, 셸)
    @param timeout_seconds: 실행 시간 제한. None이면 게이트웨이의 기본값을 씁니다.
    @param reads_external: 결과가 외부에서 온 내용인지(웹, 파일, 화면에서 읽은 글).
        그런 결과는 믿지 않는 자료로 넘기고, 그 뒤의 1등급 동작은 확인을 받습니다.
    @param sends_external: 인자가 PC 밖으로 나갈 수 있는지(PC 밖과 통신하는 MCP 서버의 도구).
        외부에서 읽은 내용이 있는 턴에서는 조회라도 확인을 받습니다.
    @param outbound_fields: 값이 그대로 PC 밖으로 나가는 인자의 이름(검색어, 여는 주소). 비밀 값으로 보이는
        글이 들었으면 게이트웨이가 보내지 않습니다. `sends_external`인 도구는 적지 않아도 모든 인자를 봅니다.
    @param secret_fields: 활동 기록에 남길 때 가릴 인자의 이름
    @param sensitive: 결과에 사용자의 사적인 내용이 담길 수 있는지(화면, 클립보드, 파일 이름, 셸의 출력,
        로그인한 웹 페이지, MCP 서버의 답). 그런 결과는 학습 데이터로 모으지 않습니다(TR-13).
    """

    name: str
    title: str
    description: str
    parameters: dict[str, Any]
    base_grade: PermissionGrade
    group: ToolGroup
    location: ExecutionLocation = ExecutionLocation.BACKEND
    unattended_allowed: bool = False
    capabilities: frozenset[ToolCapability] = frozenset()
    timeout_seconds: float | None = None
    reads_external: bool = False
    sends_external: bool = False
    outbound_fields: frozenset[str] = field(default_factory=frozenset)
    secret_fields: frozenset[str] = field(default_factory=frozenset)
    sensitive: bool = False


@dataclass(frozen=True)
class ActionSummary:
    """
    사람이 읽는 동작의 요약. 승인을 물을 때와 활동 기록에 씁니다.

    @param title: 무엇을 하는지 한 줄(예: "기억 지우기")
    @param target: 대상
    @param impact: 수행하면 생기는 영향
    @param detail: 그대로 보여 줄 내용(셸 명령 등)
    """

    title: str
    target: str | None = None
    impact: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class GradeRaise:
    """
    인자 때문에 올린 등급.

    @param grade: 올린 등급. 기본 등급보다 낮으면 게이트웨이가 무시합니다.
    @param reason: 올린 까닭. 사용자에게 그대로 보입니다.
    """

    grade: PermissionGrade
    reason: str


@dataclass(frozen=True)
class ToolContext:
    """
    도구가 실행될 때 받는 상황.

    @param turn_id: 턴의 번호
    @param conversation_id: 대화의 번호. 대화 밖에서 부르면 None
    @param channel: 요청한 길
    @param now: 지금 시각(UTC)
    """

    turn_id: str
    conversation_id: uuid.UUID | None
    channel: RequestChannel
    now: datetime


@dataclass(frozen=True)
class OperatedWindow:
    """
    도구가 다룬 창. 화면이 그 자리에 조작 중이라는 표시를 그립니다(UI-16).

    @param name: 창을 가진 프로그램의 이름
    @param rect: 창의 자리(실제 화소)
    """

    name: str
    rect: ScreenRect


@dataclass(frozen=True)
class ToolOutput:
    """
    도구 실행의 결과.

    @param text: 모델에 돌려줄 글
    @param is_error: 실패했는지
    @param summary: 활동 기록에 남길 짧은 결과. 비우면 성공이나 실패만 남깁니다.
    @param sources: 결과가 나온 웹 자료. 답 아래에 출처로 보입니다(WB-01).
    @param operated: 도구가 다룬 창. 화면에 조작 중이라는 표시를 그립니다. 없으면 None
    @param shows_page: 실패했어도 외부에서 읽은 내용(다시 읽은 페이지)을 담았는지
    @param final_answer: 모델에 맡기지 않고 사용자에게 그대로 할 답. 주면 이 결과로 턴을 끝냅니다(멈춘 화면
        조작처럼 모델이 결과를 지어내기 쉬운 때). 없으면 None
    """

    text: str
    is_error: bool = False
    summary: str | None = None
    sources: tuple[SourceRef, ...] = ()
    operated: OperatedWindow | None = None
    shows_page: bool = False
    final_answer: str | None = None


class ToolError(Exception):
    """도구가 할 일을 하지 못했을 때의 오류. 글은 모델에 그대로 돌려줍니다."""


class Tool(ABC):
    """도구 하나. 등록 항목과 실행을 함께 가집니다."""

    @property
    @abstractmethod
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """
        인자를 보고 등급을 올려야 하면 알려 줍니다. 기본은 올리지 않습니다.

        @param arguments: 형식 검증을 마친 인자
        @returns: 올릴 등급과 까닭, 올리지 않으면 None
        """
        return None

    def only_moves_view(self, arguments: dict[str, Any]) -> bool:
        """
        보는 화면을 옮기기만 하는 동작인지 알려 줍니다(사이트 열기, 링크 이동, 검색). 기본은 아닙니다.

        그런 동작은 읽기와 다를 바 없어, 외부 내용을 읽은 뒤에도 확인으로 올리지 않습니다.

        @param arguments: 형식 검증을 마친 인자
        @returns: 화면을 옮기기만 하면 True
        """
        return False

    def normalize(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """
        형식 검증 전에 모델이 흔히 틀리게 적는 인자를 뜻이 분명할 때만 바로잡습니다. 기본은 그대로 둡니다.

        작은 모델은 숫자 칸에 "second"나 "2번"을 적곤 합니다. 뜻을 알 수 없으면 그대로 두어 검증이 알리게 합니다.

        @param arguments: 모델이 넘긴 인자
        @returns: 바로잡은 인자(새 dict). 바꿀 것이 없으면 받은 것을 그대로 돌려줘도 됩니다.
        """
        return arguments

    def fit_to_request(self, arguments: dict[str, Any], request_text: str) -> dict[str, Any]:
        """
        사용자가 한 말로 보아 뜻이 분명하게 빠진 것을 인자에 채웁니다. 기본은 그대로 둡니다.

        작은 모델은 "다음 줄에 ○○라고 써"에 줄바꿈 없이 ○○만 적곤 하고, 돌려보내도 줄바꿈을 넣는 법을
        모릅니다(글자 그대로 백슬래시와 n을 적음). 사용자가 분명히 말한 것만 채웁니다.

        @param arguments: 형식 검증 전의 인자
        @param request_text: 사용자가 한 말
        @returns: 채운 인자(새 dict). 바꿀 것이 없으면 받은 것을 그대로 돌려줘도 됩니다.
        """
        return arguments

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        사용자가 한 말에 이 호출이 맞지 않음이 분명하면 까닭을 알려 줍니다. 기본은 따지지 않습니다.

        작은 모델이 이름이 비슷한 다른 도구를 고르는 일을 막습니다("프라이데이 종료"에 PC 끄기).
        승인을 묻기 전에 불리므로, 맞지 않는 호출은 승인 창도 띄우지 않고 모델에 돌려보냅니다.

        @param arguments: 형식 검증을 마친 인자
        @param request_text: 사용자가 한 말
        @returns: 모델에 돌려줄 까닭. 맞으면 None
        """
        return None

    def out_of_order(
        self, arguments: dict[str, Any], request_text: str, succeeded: frozenset[str]
    ) -> str | None:
        """
        사용자가 시킨 차례로 보아 이 호출이 아직 이르면 까닭을 알려 줍니다. 기본은 따지지 않습니다.

        "메모장 열고 ○○라고 써"에서 메모장을 열기도 전에 글을 적으면, 맨 앞에 있던 다른 창(메신저 등)에
        적히게 됩니다. `mismatch`처럼 승인을 묻기 전에 불리고, 이른 호출은 실행하지 않고 모델에 돌려보냅니다.

        @param arguments: 형식 검증을 마친 인자
        @param request_text: 사용자가 한 말
        @param succeeded: 이번 턴에 성공한 도구의 이름
        @returns: 모델에 돌려줄 까닭. 차례가 맞으면 None
        """
        return None

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """
        이 인자로 무엇을 하는지 사람이 읽는 말로 요약합니다. 기본은 도구의 이름만 씁니다.

        대상을 알아보려고 읽기만 하는 조회는 해도 되지만, 아무것도 바꾸면 안 됩니다.
        승인을 받기 전에 불립니다.

        @param arguments: 형식 검증을 마친 인자
        @raises ToolError: 대상이 없어 요약할 수 없을 때
        """
        return ActionSummary(title=self.spec.title)

    @abstractmethod
    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """
        도구를 실행합니다. 권한 확인과 승인은 게이트웨이가 이미 마쳤습니다.

        @param arguments: 형식 검증을 마친 인자
        @param context: 실행 상황
        @raises ToolError: 할 일을 하지 못했을 때
        """
