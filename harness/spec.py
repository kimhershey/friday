"""
@file spec.py
@description 자리별 실행 명세(HRN-PRF-02)의 모양과 검증입니다.
@module harness.spec

실행 명세는 자리 하나가 모델을 부를 때 쓰는 것을 묶습니다: 프로필, 생성 설정, 지시문 조각의
버전, 도구 묶음, 기억 설정, 압축 설정, 컨텍스트 예산, 반복 한도. 턴마다 명세의 버전이 실행 기록에 남습니다.
"""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.engines.profile import GenerationDefaults


class _SpecPart(BaseModel):
    """명세 항목의 공통 설정. 모르는 항목은 오타로 보고 거절합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ContextBudget(_SpecPart):
    """
    컨텍스트 구역별 토큰 예산. 바뀌지 않는 구역이 앞에 옵니다.

    @param system: 시스템 지시문(조각 파일)
    @param tools: 핵심 도구 정의
    @param memory_summary: 사용자 정보와 장기 기억 요약
    @param conversation_summary: 대화 요약
    @param recent: 최근 대화
    @param input: 이번 입력과 상황 정보. 넘으면 넘는 만큼 최근 대화 예산에서 씁니다.
    @param answer: 답변 여유
    """

    system: int = Field(default=1600, gt=0)
    tools: int = Field(default=4000, ge=0)
    memory_summary: int = Field(default=1000, ge=0)
    conversation_summary: int = Field(default=2000, ge=0)
    recent: int = Field(default=16000, gt=0)
    input: int = Field(default=500, gt=0)
    answer: int = Field(default=4000, gt=0)

    @property
    def total(self) -> int:
        """모든 구역의 합."""
        return (
            self.system
            + self.tools
            + self.memory_summary
            + self.conversation_summary
            + self.recent
            + self.input
            + self.answer
        )


class LoopLimits(_SpecPart):
    """
    반복 한도.

    @param chat_model_calls: 대화 한 턴의 모델 호출 수
    @param task_model_calls: 작업 한 단계의 모델 호출 수
    @param same_call_repeats: 같은 도구를 같은 인자로 부를 수 있는 횟수
    @param chat_turn_seconds: 대화 한 턴의 전체 시간(초)
    @param format_retries: 도구 호출 형식 오류의 재시도 횟수
    @param repeat_window: 같은 순서의 반복을 살피는 최근 호출 수
    @param progress_queries: 진행 조회 도구의 한 턴 호출 수
    @param language_retries: 다른 언어 문자가 섞였을 때 다시 생성하는 횟수(CH-01)
    @param length_continuations: 답이 출력 한도에서 끊겼을 때 이어 쓰게 하는 횟수
    @param engine_retries: 추론 서버가 첫 조각을 주기 전에 끊겼을 때 다시 부르는 횟수
    """

    chat_model_calls: int = Field(default=6, gt=0)
    task_model_calls: int = Field(default=15, gt=0)
    same_call_repeats: int = Field(default=3, gt=0)
    chat_turn_seconds: float = Field(default=60.0, gt=0)
    format_retries: int = Field(default=1, ge=0)
    repeat_window: int = Field(default=6, ge=2)
    progress_queries: int = Field(default=5, gt=0)
    language_retries: int = Field(default=1, ge=0)
    length_continuations: int = Field(default=2, ge=0)
    engine_retries: int = Field(default=1, ge=0)


class MemorySettings(_SpecPart):
    """
    기억 설정.

    @param max_items: 이번 입력의 기억 블록에 붙이는 최대 건수(문서 검색 결과용)
    @param max_tokens: 기억 블록의 최대 토큰 수
    @param extraction_prompt: 사실 추출 지시문 조각(`fact_extraction`)의 버전
    @param max_facts_per_turn: 한 턴에서 뽑는 사실의 최대 건수
    @param max_fact_characters: 사실 하나의 최대 글자 수
    @param extraction_max_tokens: 사실 추출 답의 최대 토큰 수
    """

    max_items: int = Field(default=5, ge=0)
    max_tokens: int = Field(default=2000, ge=0)
    extraction_prompt: str = "v1"
    max_facts_per_turn: int = Field(default=10, gt=0)
    max_fact_characters: int = Field(default=200, gt=0)
    extraction_max_tokens: int = Field(default=512, gt=0)


class ToolSettings(_SpecPart):
    """
    도구 설정.

    @param bundle: 도구 묶음의 이름. "none"이면 도구 없이 대화만 합니다.
    @param descriptions: 도구 설명의 버전
    @param separate_step: 모델이 도구를 부르지 않고 말로만 답했을 때, 도구 실행 단계를 따로 부를지.
        생각에서 도구를 쓰려 했거나 답이 일을 했다(하겠다)고 말할 때만 부릅니다.
    """

    bundle: str = "none"
    descriptions: str = "v1"
    separate_step: bool = True


class CompressionSettings(_SpecPart):
    """
    대화 압축 설정(HRN-CTX-02).

    @param prompt: 요약 지시문 조각(`conversation_summary`)의 버전
    @param keep_ratio: 압축한 뒤 최근 대화에 남기는 몫. 최근 대화 예산에 대한 비율입니다.
        한 번에 넉넉히 접어 두어야 요약이 턴마다 바뀌지 않고, 엔진이 앞부분 계산을 다시 씁니다.
    """

    prompt: str = "v1"
    keep_ratio: float = Field(default=0.5, gt=0.0, lt=1.0)


class VisionSettings(_SpecPart):
    """
    화면 보기, 화면 조작, 문서 읽기 설정(VI-01, PC-06, VI-03).

    @param reading_prompt: 화면을 읽는 지시문 조각(`screen_reading`)의 버전
    @param answer_max_tokens: 화면을 읽은 답의 최대 토큰 수
    @param control_prompt: 화면 조작용 지시문 조각(`screen_control`)의 버전
    @param control_max_tokens: 화면 조작에서 동작 하나를 고르는 답의 최대 토큰 수
    @param control_recent_steps: 화면 조작에서 모델에 보일 최근 동작의 수
    @param document_prompt: 문서를 읽는 지시문 조각(`document_reading`)의 버전
    @param document_max_tokens: 문서의 한 쪽을 옮겨 적은 답의 최대 토큰 수
    """

    reading_prompt: str = "v1"
    answer_max_tokens: int = Field(default=800, gt=0)
    control_prompt: str = "v2"
    # 생각을 켜 둔 모델(Gemma 4)은 동작 하나를 고르기 전에 수백 토큰을 생각에 씁니다. 한도가 작으면 생각만 하다
    # 잘려 도구를 부르지 못하므로(400에서 3번 중 1번), 생각까지 담을 수 있게 넉넉히 둡니다.
    control_max_tokens: int = Field(default=1600, gt=0)
    control_recent_steps: int = Field(default=5, ge=0)
    document_prompt: str = "v1"
    document_max_tokens: int = Field(default=2000, gt=0)


class SpeechSettings(_SpecPart):
    """
    말로 들려줄 답의 설정.

    @param summary_prompt: 긴 답을 말로 줄이는 지시문 조각(`spoken_summary`)의 버전
    @param summary_max_tokens: 줄인 말의 최대 토큰 수
    @param summary_max_answer_characters: 줄일 때 모델에 넘기는 답의 최대 글자 수
    """

    summary_prompt: str = "v1"
    summary_max_tokens: int = Field(default=200, gt=0)
    summary_max_answer_characters: int = Field(default=6000, gt=0)


class RunSpec(_SpecPart):
    """
    자리별 실행 명세.

    @param slot: 자리 이름(chat_main, chat_fast 등)
    @param version: 명세의 버전. 내용을 바꾸면 올립니다.
    @param profile: 이 명세가 맞춰진 프로필. None이면 어느 모델에나 쓰는 기본 명세입니다.
    @param prompt_pieces: 지시문 조각의 이름과 버전. 적힌 순서대로 system 메시지에 들어갑니다.
    @param generation: 프로필의 생성 기본값을 덮어쓰는 값
    """

    slot: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(gt=0)
    description: str = ""
    profile: str | None = None
    prompt_pieces: dict[str, str]
    generation: GenerationDefaults = Field(default_factory=GenerationDefaults)
    context: ContextBudget = Field(default_factory=ContextBudget)
    limits: LoopLimits = Field(default_factory=LoopLimits)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    compression: CompressionSettings = Field(default_factory=CompressionSettings)
    tools: ToolSettings = Field(default_factory=ToolSettings)
    vision: VisionSettings = Field(default_factory=VisionSettings)
    speech: SpeechSettings = Field(default_factory=SpeechSettings)

    @model_validator(mode="after")
    def _check_pieces(self) -> Self:
        if not self.prompt_pieces:
            raise ValueError("지시문 조각이 하나는 있어야 합니다")
        return self

    @property
    def label(self) -> str:
        """실행 기록에 남기는 이름. 자리, 프로필, 버전을 함께 적습니다."""
        target = self.profile if self.profile is not None else "default"
        return f"{self.slot}/{target}@v{self.version}"
