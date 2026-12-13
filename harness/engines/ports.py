"""
@file ports.py
@description 엔진 어댑터(HRN-ENG-01) — 대화와 시각 추론을 부르는 인터페이스입니다.
@module harness.engines.ports

대화 모델과 시각 모델은 한 인터페이스를 씁니다. 어댑터(llama.cpp, OpenAI 호환)가 이 약속을
지키면 하네스의 나머지는 엔진이 무엇인지 몰라도 됩니다(EX-02).
"""

from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from harness.engines.profile import GenerationDefaults, ModelProfile
from harness.messages import Message


class ToolDefinition(BaseModel):
    """
    모델에 알려 주는 도구 하나.

    @param name: 도구 이름
    @param description: 언제 쓰는지 적은 설명
    @param parameters: 인자의 JSON 스키마
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]*$")
    description: str
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


@dataclass(frozen=True)
class ChatRequest:
    """
    추론 요청 하나.

    @param messages: 표준 메시지. 앞에서부터 system, 지난 대화, 이번 입력 순서입니다.
    @param tools: 도구 정의. 순서를 바꾸지 않습니다(앞부분 재사용).
    @param generation: 생성 설정. 프로필의 기본값에 실행 명세를 덮어쓴 값
    @param reasoning: 깊은 추론을 켤지
    @param image_urls: 이미지의 저장 키와, 엔진에 넘길 데이터 주소. 부르는 쪽이 Data Storage에서 읽어 채웁니다.
    @param require_tool: 글 없이 도구 호출만 받을지. 엔진이 출력을 도구 호출로 묶습니다.
        도구를 엔진에 목록으로 넘기는 프로필(`ModelProfile.can_require_tool`)에서만 씁니다.
    """

    messages: Sequence[Message]
    tools: Sequence[ToolDefinition] = ()
    generation: GenerationDefaults = field(default_factory=GenerationDefaults)
    reasoning: bool = False
    image_urls: Mapping[str, str] = field(default_factory=dict)
    require_tool: bool = False


class FinishReason(StrEnum):
    """생성이 끝난 까닭."""

    STOP = "stop"
    LENGTH = "length"
    TOOL_CALLS = "tool_calls"
    OTHER = "other"


@dataclass(frozen=True)
class Usage:
    """
    토큰 사용량.

    @param prompt_tokens: 입력 토큰 수
    @param completion_tokens: 생성한 토큰 수
    @param cached_tokens: 입력 가운데 재사용한 토큰 수. 엔진이 알려 주지 않으면 None
    """

    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int | None = None


@dataclass(frozen=True)
class TextDelta:
    """답의 글 조각."""

    text: str


@dataclass(frozen=True)
class ReasoningDelta:
    """추론 내용의 글 조각. 음성으로 읽지 않습니다."""

    text: str


@dataclass(frozen=True)
class ToolCallDelta:
    """
    도구 호출의 조각. 같은 index의 조각을 이어 붙이면 호출 하나가 됩니다.

    @param index: 한 답 안에서 몇 번째 호출인지
    @param id: 호출 번호(첫 조각에만 옴)
    @param name: 도구 이름(첫 조각에만 옴)
    @param arguments: 인자 JSON의 조각
    """

    index: int
    id: str | None = None
    name: str | None = None
    arguments: str = ""


@dataclass(frozen=True)
class Finished:
    """
    생성의 끝.

    @param reason: 끝난 까닭
    @param usage: 토큰 사용량. 엔진이 알려 주지 않으면 None
    """

    reason: FinishReason
    usage: Usage | None = None


EngineEvent = TextDelta | ReasoningDelta | ToolCallDelta | Finished


class ChatEngine(Protocol):
    """대화와 시각 추론 엔진의 인터페이스."""

    @property
    def profile(self) -> ModelProfile:
        """이 엔진에 올라가 있는 모델의 프로필."""
        ...

    def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
        """
        답을 조각으로 받아 옵니다. 마지막 조각은 항상 `Finished`입니다.

        받는 쪽이 반복을 그만두면(취소) 엔진으로 가는 연결도 닫습니다.
        """
        ...

    async def count_tokens(self, text: str) -> int | None:
        """글의 토큰 수를 셉니다. 엔진이 세어 주지 않으면 None을 내줍니다."""
        ...

    async def is_ready(self) -> bool:
        """모델이 올라가 요청을 받을 수 있는지 봅니다."""
        ...
