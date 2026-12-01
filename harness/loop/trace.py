"""
@file trace.py
@description 실행 루프(HRN-LOOP-07) — 턴 하나의 실행 기록과 그것을 남기는 인터페이스입니다.
@module harness.loop.trace

기록에는 수치와 분류만 담습니다. 대화의 글은 메시지로 따로 저장하므로 여기에 넣지 않습니다.
평가 하네스와 실패 분석이 이 기록을 읽습니다.
"""

from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from harness.loop.modes import ExecutionMode


class TurnOutcome(StrEnum):
    """턴이 어떻게 끝났는지."""

    COMPLETED = "completed"
    CANCELLED = "cancelled"
    LIMIT_REACHED = "limit_reached"
    FAILED = "failed"


class StopReason(StrEnum):
    """턴이 한도나 오류로 멈춘 까닭. 화면과 음성의 안내 문구는 이 값으로 고릅니다."""

    MODEL_CALL_LIMIT = "model_call_limit"
    TIME_LIMIT = "time_limit"
    REPEATED_TOOL_CALL = "repeated_tool_call"
    TOOL_FORMAT = "tool_format"
    CONTEXT_OVERFLOW = "context_overflow"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    ENGINE_TIMEOUT = "engine_timeout"
    ENGINE_ERROR = "engine_error"


class FailureClass(StrEnum):
    """실패의 분류. 실행 명세를 고칠 때 어디를 볼지 알려 줍니다."""

    RETRIEVAL = "retrieval"  # 검색: 필요한 기억이나 자료를 못 찾음
    REASONING = "reasoning"  # 추론: 자료는 있는데 답이 틀림
    FLOW = "flow"  # 흐름 제어: 형식, 순서, 규칙을 어김
    EFFICIENCY = "efficiency"  # 효율: 한도나 시간을 넘김


class _TraceModel(BaseModel):
    """실행 기록 항목의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ModelCallTrace(_TraceModel):
    """
    모델 호출 하나의 기록.

    @param first_token_ms: 첫 조각이 오기까지 걸린 시간
    @param discarded: 한국어 점검이나 형식 오류로 버리고 다시 부른 호출인지
    """

    index: int = Field(ge=0)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    first_token_ms: int | None = None
    total_ms: int = Field(ge=0)
    finish_reason: str | None = None
    discarded: bool = False


class ToolCallTrace(_TraceModel):
    """도구 호출 하나의 기록. 인자의 내용은 담지 않습니다."""

    name: str
    duration_ms: int = Field(ge=0)
    is_error: bool = False


class TurnTrace(_TraceModel):
    """
    턴 하나의 실행 기록.

    @param spec_label: 실행 명세의 이름과 버전
    @param prompt_pieces: 쓴 지시문 조각의 이름과 버전
    @param zone_tokens: 컨텍스트 구역별 토큰 수(마지막 모델 호출 기준)
    @param dropped_messages: 예산 때문에 뺀 지난 메시지 수
    @param language_retries: 다른 나라 글자가 섞여 다시 생성한 횟수
    @param language_stripped: 다시 생성해도 섞여 나와 글자를 지웠는지
    """

    turn_id: str
    conversation_id: str | None = None
    slot: str
    spec_label: str
    profile_id: str
    prompt_pieces: tuple[tuple[str, str], ...] = ()
    mode: ExecutionMode
    started_at: datetime
    duration_ms: int = Field(ge=0)
    model_calls: tuple[ModelCallTrace, ...] = ()
    tool_calls: tuple[ToolCallTrace, ...] = ()
    zone_tokens: dict[str, int] = Field(default_factory=dict)
    dropped_messages: int = 0
    language_retries: int = 0
    language_stripped: bool = False
    outcome: TurnOutcome
    stop_reason: StopReason | None = None


class TraceSink(Protocol):
    """실행 기록을 남기는 곳의 인터페이스. 백엔드는 DB에, 평가 하네스는 메모리에 남깁니다."""

    async def record(self, trace: TurnTrace) -> None:
        """실행 기록 하나를 남깁니다."""
        ...


class InMemoryTraceSink:
    """실행 기록을 메모리에 모으는 저장소. 테스트와 평가 하네스에 씁니다."""

    def __init__(self) -> None:
        self.traces: list[TurnTrace] = []

    async def record(self, trace: TurnTrace) -> None:
        """실행 기록 하나를 목록에 더합니다."""
        self.traces.append(trace)
