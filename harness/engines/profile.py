"""
@file profile.py
@description 엔진 어댑터(HRN-ENG-06) — 모델 프로필의 모양과 검증입니다.
@module harness.engines.profile

프로필은 모델마다 다른 점(대화 형식, 도구 호출 형식, 추론 제어, 입력 종류, 권장 설정)을
적은 설정 파일입니다. 새 모델은 프로필 파일 하나를 더하면 쓸 수 있습니다(EX-06).
"""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TemplateSource(StrEnum):
    """대화 템플릿을 어디에서 가져오는지."""

    BUILTIN = "builtin"  # 모델 파일에 내장된 것
    FILE = "file"  # 프로필이 지정한 파일


class SystemRoleMode(StrEnum):
    """시스템 메시지를 받는 방식."""

    NATIVE = "native"  # 모델이 system 역할을 자체 지원
    MERGE_INTO_FIRST_USER = "merge_into_first_user"  # 첫 user 메시지 앞에 합침


class RoleOrder(StrEnum):
    """user와 assistant가 번갈아 와야 하는지."""

    STRICT = "strict"
    FREE = "free"


class ToolDelivery(StrEnum):
    """도구 정의를 넘기고 호출을 읽는 방식."""

    ENGINE = "engine"  # 엔진 기능: 모델 고유의 호출 형식을 엔진이 읽어 냄(기본)
    GENERIC = "generic"  # 범용 형식: 엔진이 정한 JSON 형식
    TEXT = "text"  # 글 규약: system 메시지에 글로 적고 출력 해석기가 읽어 냄
    NONE = "none"  # 도구 호출을 쓰지 않음(검증 전의 기본 프로필)


class ToolResultRole(StrEnum):
    """도구 결과를 받는 역할."""

    TOOL = "tool"
    USER = "user"


class InputKind(StrEnum):
    """모델이 받는 입력의 종류."""

    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


class _ProfilePart(BaseModel):
    """프로필 항목의 공통 설정. 모르는 항목은 오타로 보고 거절합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ChatTemplate(_ProfilePart):
    """
    대화 템플릿.

    @param source: 내장 템플릿을 쓸지, 지정한 파일을 쓸지
    @param path: 파일을 쓸 때 `profiles/` 기준의 상대 경로
    """

    source: TemplateSource = TemplateSource.BUILTIN
    path: str | None = None

    @model_validator(mode="after")
    def _check_path(self) -> Self:
        if self.source is TemplateSource.FILE and not self.path:
            raise ValueError("템플릿 파일을 쓰려면 path가 있어야 합니다")
        return self


class ReasoningControl(_ProfilePart):
    """
    추론 제어.

    @param supported: 깊은 추론을 지원하는지
    @param template_option: 켜고 끄는 대화 템플릿 옵션의 이름. 없으면 엔진에 넘기지 않습니다.
    @param open_marker: 답 안에서 추론 내용이 시작되는 표시. 엔진이 따로 나눠 주면 비워 둡니다.
    @param close_marker: 추론 내용이 끝나는 표시
    @param prefill: 답의 첫머리에 미리 채워 두는 글(생각을 여는 토큰). 대화가 길어지면 지난 답의 모양을 따라
        생각을 건너뛰는 모델에 씁니다. 엔진이 이어 쓴 생각을 추론 내용으로 나눠 줘야 합니다.
        추론을 끈 요청과, 도구 호출만 받는 요청(엔진의 문법과 부딪힘)에는 채우지 않습니다.
    """

    supported: bool = False
    template_option: str | None = None
    open_marker: str | None = None
    close_marker: str | None = None
    prefill: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _check_markers(self) -> Self:
        if (self.open_marker is None) != (self.close_marker is None):
            raise ValueError("추론 내용의 시작 표시와 끝 표시는 함께 적어야 합니다")
        return self


class ImageInput(_ProfilePart):
    """
    이미지 입력.

    @param tokens_per_image: 이미지 한 장이 차지하는 토큰 수(실측값)
    @param recommended_long_side: 권장 해상도(긴 변의 픽셀 수)
    @param max_images: 한 번에 받는 장수
    """

    tokens_per_image: int = Field(default=0, ge=0)
    recommended_long_side: int = Field(default=0, ge=0)
    max_images: int = Field(default=0, ge=0)


class ContextLength(_ProfilePart):
    """
    컨텍스트 길이.

    @param maximum: 모델이 받는 최대 토큰 수
    @param operating: 운영에서 쓰는 토큰 수
    """

    maximum: int = Field(gt=0)
    operating: int = Field(gt=0)

    @model_validator(mode="after")
    def _check_range(self) -> Self:
        if self.operating > self.maximum:
            raise ValueError("운영값은 최대치를 넘을 수 없습니다")
        return self


class GenerationDefaults(_ProfilePart):
    """
    생성 기본값. 모델 배포처의 권장값에서 시작합니다. None은 엔진의 기본값을 따른다는 뜻입니다.

    @param stop: 중지 문자열
    """

    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    top_p: float | None = Field(default=None, gt=0.0, le=1.0)
    top_k: int | None = Field(default=None, ge=0)
    min_p: float | None = Field(default=None, ge=0.0, le=1.0)
    repeat_penalty: float | None = Field(default=None, gt=0.0)
    max_tokens: int | None = Field(default=None, gt=0)
    stop: tuple[str, ...] = ()

    def merged_with(self, override: "GenerationDefaults") -> "GenerationDefaults":
        """
        다른 설정에서 채워진 값만 덮어쓴 새 설정을 만듭니다.

        @param override: 덮어쓸 설정(자리별 실행 명세의 생성 설정)
        """
        changed = override.model_dump(exclude_none=True, exclude_defaults=True)
        return self.model_copy(update=changed)


class ProfileOverrides(_ProfilePart):
    """
    이 모델에만 적용할 파일. 경로는 `profiles/` 기준의 상대 경로입니다.

    @param prompt_pieces: 지시문 조각 이름과 덮어쓸 파일
    @param tool_descriptions: 도구 설명 파일
    @param examples: 예시 파일
    """

    prompt_pieces: dict[str, str] = Field(default_factory=dict)
    tool_descriptions: str | None = None
    examples: str | None = None


class ModelProfile(_ProfilePart):
    """
    모델 프로필.

    @param id: 프로필 이름. 파일 이름과 같습니다.
    @param display_name: 화면에 보이는 이름
    @param verified: 실제 모델로 검증(V7)을 마쳤는지. False면 값이 출발점일 뿐입니다.
    @param engines: 호환 엔진
    @param inputs: 입력 종류
    @param neutralize: 모델의 특수 토큰 문자열. 외부 글에서는 무력화하고, 답에 글로 새어 나오면 그 문장을 내보내지 않습니다.
    @param match: 모델 이름에 이 글이 들어 있으면 이 프로필을 연결합니다(가져올 때, 소문자).
    """

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    display_name: str = Field(min_length=1)
    verified: bool = False
    engines: tuple[str, ...] = ("llama_cpp",)
    inputs: tuple[InputKind, ...] = (InputKind.TEXT,)
    template: ChatTemplate = Field(default_factory=ChatTemplate)
    system_role: SystemRoleMode = SystemRoleMode.NATIVE
    role_order: RoleOrder = RoleOrder.FREE
    tool_delivery: ToolDelivery = ToolDelivery.NONE
    tool_result_role: ToolResultRole = ToolResultRole.TOOL
    reasoning: ReasoningControl = Field(default_factory=ReasoningControl)
    image: ImageInput = Field(default_factory=ImageInput)
    context: ContextLength
    generation: GenerationDefaults = Field(default_factory=GenerationDefaults)
    neutralize: tuple[str, ...] = ()
    match: tuple[str, ...] = ()
    overrides: ProfileOverrides = Field(default_factory=ProfileOverrides)

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """항목 사이에 어긋나는 값이 없는지 확인합니다."""
        if InputKind.TEXT not in self.inputs:
            raise ValueError("대화 모델의 프로필은 글 입력을 받아야 합니다")
        if InputKind.IMAGE in self.inputs and self.image.max_images < 1:
            raise ValueError("이미지를 받는 프로필은 image.max_images가 1 이상이어야 합니다")
        if not self.engines:
            raise ValueError("호환 엔진이 하나는 있어야 합니다")
        return self

    @property
    def supports_images(self) -> bool:
        """이미지를 받는지."""
        return InputKind.IMAGE in self.inputs

    @property
    def supports_tools(self) -> bool:
        """도구 호출을 쓰는지."""
        return self.tool_delivery is not ToolDelivery.NONE

    @property
    def can_require_tool(self) -> bool:
        """글 없이 도구 호출만 받도록 엔진에 시킬 수 있는지. 도구를 엔진에 목록으로 넘길 때만 됩니다."""
        return self.tool_delivery in (ToolDelivery.ENGINE, ToolDelivery.GENERIC)
