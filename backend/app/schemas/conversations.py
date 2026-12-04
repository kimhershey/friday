"""
@file conversations.py
@description 대화(SVC-CONV) — 대화 API의 요청과 응답, 답을 보내는 스트림의 사건 모양입니다.
@module backend.app.schemas.conversations

화면에는 사용자의 말과 모델의 답만 보냅니다. 하네스가 붙인 블록(상황, 기억)과 도구 결과의
원문은 보내지 않습니다. 멈춘 까닭은 코드로만 보내고 문구는 웹이 고릅니다(UI-08).
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_INPUT_CHARACTERS = 20000


class Channel(StrEnum):
    """입력 경로. 음성은 음성 단계에서 호스트 에이전트를 거쳐 들어옵니다."""

    SCREEN = "screen"


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ConversationSummary(_Schema):
    """
    대화 목록의 한 줄.

    @param recorded: 학습 데이터로 모아도 되는 대화인지. False면 기록하지 않는 대화입니다.
    """

    id: uuid.UUID
    title: str | None
    recorded: bool = True
    created_at: datetime
    updated_at: datetime


class ConversationUpdateBody(_Schema):
    """
    대화에서 바꿀 값.

    @param recorded: 학습 데이터로 모아도 되는지. False로 바꾸면 남겨 둔 입력의 전문도 지웁니다.
    """

    recorded: bool


class ConversationList(_Schema):
    """대화 목록."""

    items: list[ConversationSummary]


class StopReportView(_Schema):
    """
    턴을 멈출 때까지 도구로 한 일(AG-03). 일의 이름만 보내고 문구는 웹이 고릅니다.

    @param done: 마친 일
    @param failed: 실패한 일
    @param unfinished: 하던 중에 멈춰 끝났는지 알 수 없는 일
    @param skipped: 하지 않은 일
    """

    done: list[str]
    failed: list[str]
    unfinished: list[str]
    skipped: list[str]


class SourceView(_Schema):
    """
    답을 만들 때 찾아본 웹 자료 하나. 답 아래에 링크로 보입니다(WB-01).

    @param title: 자료의 이름
    @param url: 자료의 주소
    """

    title: str
    url: str


class MessageView(_Schema):
    """
    화면에 보이는 메시지 하나.

    @param role: 누구의 글인지. notice는 턴을 멈췄다는 알림이고 글 대신 `stop_report`를 담습니다.
    @param text: 사용자의 말이나 모델의 답(블록 제외)
    @param reasoning: 추론 내용. 화면에는 접어서 보입니다.
    @param interrupted: 답하는 중에 멈췄는지
    @param stop_report: 턴을 멈춘 알림이면, 그때까지 한 일
    @param sources: 답을 만들 때 찾아본 웹 자료
    """

    id: uuid.UUID
    role: Literal["user", "assistant", "notice"]
    text: str
    reasoning: str | None = None
    source: str
    turn_index: int
    interrupted: bool = False
    stop_report: StopReportView | None = None
    sources: list[SourceView] = Field(default_factory=list)
    created_at: datetime


class MessageList(_Schema):
    """
    대화의 메시지 목록.

    @param answering: 이 대화에서 턴이 돌고 있는지. 멈춘 직후에는 저장이 끝날 때까지 True입니다.
    """

    conversation: ConversationSummary
    items: list[MessageView]
    answering: bool = False


class TurnRequestBody(_Schema):
    """
    턴 하나의 요청.

    @param text: 사용자의 말
    @param channel: 입력 경로
    @param reasoning: 깊은 추론을 켤지(CH-06)
    """

    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARACTERS)
    channel: Channel = Channel.SCREEN
    reasoning: bool = False

    @field_validator("text")
    @classmethod
    def _text_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("빈 말은 보낼 수 없습니다")
        return value


class TurnStartedEvent(_Schema):
    """턴을 시작했다는 사건."""

    type: Literal["turn.started"] = "turn.started"
    turn_id: str
    conversation_id: uuid.UUID
    turn_index: int
    model_name: str


class AnswerDeltaEvent(_Schema):
    """답의 조각. 문장 단위로 옵니다."""

    type: Literal["answer.delta"] = "answer.delta"
    text: str


class ReasoningDeltaEvent(_Schema):
    """추론 내용의 조각."""

    type: Literal["reasoning.delta"] = "reasoning.delta"
    text: str


class AnswerRestartedEvent(_Schema):
    """지금까지 받은 답을 지우고 다시 받으라는 사건."""

    type: Literal["answer.restarted"] = "answer.restarted"


class ToolActivityEvent(_Schema):
    """
    도구 실행의 시작과 끝.

    @param name: 도구 이름. 시작할 때만 옵니다.
    @param title: 화면에 보이는 도구의 이름. 시작할 때만 옵니다.
    """

    type: Literal["tool.started", "tool.finished"]
    call_id: str
    name: str | None = None
    title: str | None = None
    is_error: bool = False


class TurnCompletedEvent(_Schema):
    """
    턴이 끝났다는 사건. 언제나 마지막 사건입니다.

    @param outcome: 어떻게 끝났는지(completed, limit_reached, failed)
    @param stop_reason: 한도나 오류로 멈췄으면 그 까닭의 코드
    @param user_message: 저장된 사용자의 말
    @param assistant_message: 저장된 모델의 답. 답이 없으면 None
    """

    type: Literal["turn.completed"] = "turn.completed"
    outcome: str
    stop_reason: str | None = None
    user_message: MessageView | None = None
    assistant_message: MessageView | None = None


TurnStreamEvent = (
    TurnStartedEvent
    | AnswerDeltaEvent
    | ReasoningDeltaEvent
    | AnswerRestartedEvent
    | ToolActivityEvent
    | TurnCompletedEvent
)
