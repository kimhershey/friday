"""
@file messages.py
@description 표준 메시지 — 하네스 안에서 모델과 주고받는 말의 한 가지 모양입니다.
@module harness.messages

모델마다 다른 대화 형식은 엔진 어댑터의 입력 변환(HRN-ENG-05)이 프로필을 보고 맞춥니다.
하네스의 나머지와 백엔드는 이 모양만 다룹니다(EX-06).
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Role(StrEnum):
    """메시지의 역할."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class Source(StrEnum):
    """
    메시지가 어디에서 왔는지.

    HARNESS와 MODEL은 system 메시지와 assistant 메시지에 붙고, 나머지는 설계안의 출처 구분입니다.
    """

    VOICE = "voice"
    SCREEN = "screen"
    SYSTEM_EVENT = "system_event"
    BUILTIN_TOOL = "builtin_tool"
    MCP_TOOL = "mcp_tool"
    EXTERNAL = "external"
    HARNESS = "harness"
    MODEL = "model"


class Trust(StrEnum):
    """내용을 지시로 믿어도 되는지. 외부 자료와 MCP 도구의 결과는 믿지 않습니다."""

    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"


class BlockKind(StrEnum):
    """user 메시지 안에서 하네스가 붙인 블록의 종류. 사용자의 말에는 블록이 없습니다."""

    SITUATION = "situation"
    MEMORY = "memory"
    EVENT = "event"


class _Frozen(BaseModel):
    """바뀌지 않는 값 객체의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class TextPart(_Frozen):
    """
    글 조각.

    @param text: 글
    @param block: 하네스가 붙인 블록이면 그 종류. 사용자의 말이나 모델의 답이면 None
    """

    type: Literal["text"] = "text"
    text: str
    block: BlockKind | None = None


class ImagePart(_Frozen):
    """
    이미지 조각. 이미지 자체는 Data Storage에 있고 여기에는 저장 키만 둡니다(규칙 6).

    @param storage_key: "종류/이름" 꼴의 저장 키
    """

    type: Literal["image"] = "image"
    storage_key: str = Field(min_length=1)


ContentPart = Annotated[TextPart | ImagePart, Field(discriminator="type")]


class ToolCall(_Frozen):
    """
    모델이 요청한 도구 호출 하나.

    @param id: 호출 번호. 도구 결과 메시지가 이 번호로 짝을 맞춥니다.
    @param name: 도구 이름
    @param arguments: 인자
    """

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class StopReport(_Frozen):
    """
    사용자가 턴을 멈췄을 때, 그때까지 도구로 한 일. 화면이 어디까지 했는지 보이는 데 씁니다(AG-03).

    @param done: 마친 일의 이름
    @param failed: 실패한 일의 이름
    @param unfinished: 하던 중에 멈춰, 끝났는지 알 수 없는 일의 이름
    @param skipped: 하지 않은 일의 이름
    """

    done: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    unfinished: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()


class SourceRef(_Frozen):
    """
    답을 만들 때 찾아본 웹 자료 하나(WB-01).

    @param title: 자료의 이름(페이지의 제목)
    @param url: 자료의 주소
    """

    title: str
    url: str


class MessageMeta(_Frozen):
    """
    메시지의 부가 정보. 모델에는 보내지 않습니다.

    @param created_at: 만든 시각(UTC)
    @param turn_index: 대화 안에서의 턴 번호
    @param stt_confidence: 음성 인식 신뢰도(음성 입력일 때)
    @param was_interrupted: 답하는 중에 사용자가 끼어들었는지
    @param spoken_chars: 실제로 소리 낸 글자 수(끼어들기로 끊겼을 때)
    @param token_count: 토큰 수(엔진이 알려 준 값이나 추정값)
    @param stop_report: 턴을 멈춘 알림이면, 그때까지 한 일
    @param sources: 답을 만들 때 찾아본 웹 자료(assistant의 마지막 답에만)
    @param sensitive: 사적인 내용이 담길 수 있는 도구의 결과인지(tool만). 학습 데이터로 모을 때 뺍니다.
    """

    created_at: datetime | None = None
    turn_index: int | None = Field(default=None, ge=0)
    stt_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    was_interrupted: bool = False
    spoken_chars: int | None = Field(default=None, ge=0)
    token_count: int | None = Field(default=None, ge=0)
    stop_report: StopReport | None = None
    sources: tuple[SourceRef, ...] = ()
    sensitive: bool = False


class Message(_Frozen):
    """
    표준 메시지 하나.

    @param role: 역할
    @param parts: 내용 조각. user 메시지는 블록(상황, 기억, 알림), 이미지, 사용자의 말 순서입니다.
    @param tool_calls: 도구 호출(assistant만)
    @param tool_call_id: 어느 호출의 결과인지(tool만)
    @param reasoning: 추론 내용. 따로 저장하고 다음 입력에는 넣지 않습니다.
    @param source: 출처
    @param trust: 신뢰 여부
    @param meta: 부가 정보
    """

    role: Role
    parts: tuple[ContentPart, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    reasoning: str | None = None
    source: Source
    trust: Trust = Trust.TRUSTED
    meta: MessageMeta = Field(default_factory=MessageMeta)

    @model_validator(mode="after")
    def _check_role_fields(self) -> Self:
        """역할에 맞지 않는 항목이 채워졌는지 확인합니다."""
        if self.tool_calls and self.role is not Role.ASSISTANT:
            raise ValueError("도구 호출은 assistant 메시지에만 둘 수 있습니다")
        if self.role is Role.TOOL and not self.tool_call_id:
            raise ValueError("tool 메시지에는 도구 호출 번호가 있어야 합니다")
        if self.role is not Role.TOOL and self.tool_call_id is not None:
            raise ValueError("도구 호출 번호는 tool 메시지에만 둘 수 있습니다")
        if self.reasoning is not None and self.role is not Role.ASSISTANT:
            raise ValueError("추론 내용은 assistant 메시지에만 둘 수 있습니다")
        return self

    @property
    def text(self) -> str:
        """모델에 보내는 글 전체. 블록은 꼬리표로 감싸고 조각 사이는 줄을 바꿉니다."""
        return "\n".join(
            render_text_part(part) for part in self.parts if isinstance(part, TextPart)
        )

    @property
    def plain_text(self) -> str:
        """블록을 뺀 글. 화면에 보이는 사용자의 말이나 모델의 답입니다."""
        plain = (
            part.text for part in self.parts if isinstance(part, TextPart) and part.block is None
        )
        return "\n".join(plain)

    @property
    def images(self) -> tuple[ImagePart, ...]:
        """이미지 조각만 모은 것."""
        return tuple(part for part in self.parts if isinstance(part, ImagePart))


def render_text_part(part: TextPart) -> str:
    """
    글 조각을 모델에 보내는 글로 바꿉니다.

    @param part: 글 조각
    @returns 블록이면 `<종류>`와 `</종류>`로 감싼 글, 아니면 글 그대로
    """
    if part.block is None:
        return part.text
    return f"<{part.block.value}>\n{part.text}\n</{part.block.value}>"


def system_message(text: str) -> Message:
    """하네스가 만든 system 메시지를 만듭니다."""
    return Message(role=Role.SYSTEM, parts=(TextPart(text=text),), source=Source.HARNESS)


def user_message(
    text: str,
    *,
    source: Source = Source.SCREEN,
    blocks: tuple[TextPart, ...] = (),
    images: tuple[ImagePart, ...] = (),
    meta: MessageMeta | None = None,
) -> Message:
    """
    user 메시지를 만듭니다. 조각은 블록, 이미지, 사용자의 말 순서로 놓습니다.

    @param text: 사용자의 말. 알림만 전할 때는 빈 글
    @param source: 출처(음성, 화면 입력, 시스템 알림)
    @param blocks: 하네스가 붙이는 블록
    @param images: 이미지
    @param meta: 부가 정보
    """
    parts: list[ContentPart] = [*blocks, *images]
    if text:
        parts.append(TextPart(text=text))
    return Message(
        role=Role.USER,
        parts=tuple(parts),
        source=source,
        meta=meta if meta is not None else MessageMeta(),
    )


def assistant_message(
    text: str,
    *,
    tool_calls: tuple[ToolCall, ...] = (),
    reasoning: str | None = None,
    meta: MessageMeta | None = None,
) -> Message:
    """모델의 답으로 assistant 메시지를 만듭니다."""
    parts: tuple[ContentPart, ...] = (TextPart(text=text),) if text else ()
    return Message(
        role=Role.ASSISTANT,
        parts=parts,
        tool_calls=tool_calls,
        reasoning=reasoning,
        source=Source.MODEL,
        meta=meta if meta is not None else MessageMeta(),
    )


def tool_message(
    tool_call_id: str,
    text: str,
    *,
    source: Source = Source.BUILTIN_TOOL,
    trust: Trust = Trust.TRUSTED,
    meta: MessageMeta | None = None,
) -> Message:
    """도구 결과로 tool 메시지를 만듭니다. MCP 도구와 외부 자료는 신뢰하지 않음으로 넘깁니다."""
    return Message(
        role=Role.TOOL,
        parts=(TextPart(text=text),),
        tool_call_id=tool_call_id,
        source=source,
        trust=trust,
        meta=meta if meta is not None else MessageMeta(),
    )


# 민감한 도구의 결과를 학습 데이터에서 뺐을 때 그 자리에 두는 글. 모델에 넣는 입력에는 쓰지 않습니다.
SENSITIVE_RESULT_PLACEHOLDER = "[민감한 도구의 결과라 모으지 않음]"


def hide_sensitive_results(messages: Sequence[Message]) -> tuple[Message, ...]:
    """
    민감하다고 표시한 도구의 결과를 자리 표시로 바꿉니다(TR-13). 도구를 부른 사실과 인자는 남습니다.

    학습 데이터로 모을 때만 씁니다. 대화에 저장한 메시지와 모델에 넣는 입력은 바꾸지 않습니다.

    @param messages: 표준 메시지(순서 그대로)
    @returns: 같은 순서의 메시지. 민감한 결과만 글이 바뀝니다.
    """
    hidden: list[Message] = []
    for message in messages:
        if message.role is Role.TOOL and message.meta.sensitive:
            placeholder = (TextPart(text=SENSITIVE_RESULT_PLACEHOLDER),)
            hidden.append(message.model_copy(update={"parts": placeholder}))
        else:
            hidden.append(message)
    return tuple(hidden)
