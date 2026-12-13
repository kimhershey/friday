"""
@file slot_runtime_service.py
@description 모델 관리(SVC-MODEL) — 자리 이름으로 턴 실행기를 내줍니다. 대화 서비스는 모델을 모르고 자리만 압니다.
@module backend.app.services.slot_runtime_service

자리에 꽂힌 모델과 프로필을 DB에서 읽어, 그에 맞는 실행 명세와 지시문으로 턴 실행기를 조립합니다.
자리 배정이 바뀌면 다음 요청에서 새로 조립합니다(EX-05). 자리 배정은 GPU 운영 모드마다 따로 있으므로,
작업 실행기가 운영 모드를 바꾸면 다음 요청부터 그 모드의 모델을 씁니다(NF-03).
"""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from backend.app.ports.chat_engines import ChatEngineProvider, EngineState
from harness.context.assembler import ContextAssembler
from harness.context.compressor import ConversationSummarizer
from harness.context.memory import FactExtractor
from harness.context.spoken_summary import SpokenSummarizer
from harness.context.tokens import HeuristicTokenCounter, TokenCounter
from harness.engines.profile import ModelProfile
from harness.engines.profile_loader import load_profile_or_default, load_spec
from harness.loop.document_reader import DocumentReader
from harness.loop.screen_operator import ScreenOperator
from harness.loop.screen_reader import ScreenReader
from harness.loop.tools import NullToolProvider, ToolProvider
from harness.loop.trace import InputRecordSink, TraceSink
from harness.loop.turn_runner import TurnRunner
from harness.prompts.loader import build_system_prompt, load_piece
from harness.spec import RunSpec
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.models import ModelStatus
from shared.domain.operating_mode import (
    OPERATING_MODE_SETTING_KEY,
    OperatingMode,
    parse_operating_mode,
)

# 요약과 사실 추출 지시문 조각의 이름. 버전은 실행 명세가 정합니다.
_SUMMARY_PIECE = "conversation_summary"
_FACT_EXTRACTION_PIECE = "fact_extraction"
_SCREEN_READING_PIECE = "screen_reading"
_SCREEN_CONTROL_PIECE = "screen_control"
_DOCUMENT_READING_PIECE = "document_reading"
_SPOKEN_SUMMARY_PIECE = "spoken_summary"


class SlotEmptyError(Exception):
    """자리에 쓸 수 있는 모델이 꽂혀 있지 않을 때의 오류."""

    def __init__(self, slot: str) -> None:
        super().__init__(f"{slot} 자리에 쓸 수 있는 모델이 없습니다")
        self.slot = slot


@dataclass(frozen=True)
class SlotRuntime:
    """
    자리 하나의 실행 구성.

    @param slot: 자리 이름
    @param model_id: 꽂힌 모델의 번호
    @param model_name: 꽂힌 모델의 이름
    @param profile: 모델의 프로필
    @param spec: 자리별 실행 명세
    @param assembler: 컨텍스트 조립기
    @param runner: 턴 실행기
    @param summarizer: 오래된 턴을 요약으로 접는 요약기
    @param fact_extractor: 턴에서 오래 기억할 사실을 뽑는 추출기
    @param counter: 토큰 수를 세는 도구
    @param screen_reader: 화면을 찍은 그림을 읽어 주는 호출
    @param screen_operator: 화면 조작의 한 걸음을 정하는 호출
    @param document_reader: 문서의 한 쪽을 그린 그림에서 글을 옮겨 적는 호출
    @param spoken_summarizer: 글로 쓴 긴 답을 말로 들려줄 요약으로 줄이는 요약기
    """

    slot: str
    model_id: uuid.UUID
    model_name: str
    profile: ModelProfile
    spec: RunSpec
    assembler: ContextAssembler
    runner: TurnRunner
    summarizer: ConversationSummarizer
    fact_extractor: FactExtractor
    counter: TokenCounter
    screen_reader: ScreenReader
    screen_operator: ScreenOperator
    document_reader: DocumentReader
    spoken_summarizer: SpokenSummarizer


class SlotRuntimeService:
    """
    자리별 실행 구성을 만들고 간직하는 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param engines: 자리별 추론 엔진을 내주는 어댑터
    @param trace_sink: 실행 기록을 남기는 곳
    @param input_sink: 모델에 넣은 입력의 전문을 남기는 곳. 비우면 남기지 않습니다.
    @param tools: 도구 제공자. 도구 단계 전에는 빈 제공자를 씁니다.
    @param clock: 흐른 시간을 재는 시계(초)
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        engines: ChatEngineProvider,
        trace_sink: TraceSink,
        tools: ToolProvider | None = None,
        clock: Callable[[], float] = time.monotonic,
        input_sink: InputRecordSink | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._engines = engines
        self._trace_sink = trace_sink
        self._input_sink = input_sink
        self._tools = tools if tools is not None else NullToolProvider()
        self._clock = clock
        self._cache: dict[str, tuple[tuple[uuid.UUID, str | None], SlotRuntime]] = {}
        # 마지막으로 읽은 GPU 운영 모드. 작업 실행기가 고치므로 자리를 내줄 때마다 다시 읽습니다.
        self.operating_mode = OperatingMode.NORMAL

    def _build(
        self, slot: str, model_id: uuid.UUID, model_name: str, profile_id: str | None
    ) -> SlotRuntime:
        """자리의 실행 구성을 조립합니다."""
        profile = load_profile_or_default(profile_id)
        spec = load_spec(slot, profile.id)
        system_prompt = build_system_prompt(spec, profile)
        counter = HeuristicTokenCounter()
        assembler = ContextAssembler(
            spec=spec,
            profile=profile,
            system_prompt=system_prompt,
            counter=counter,
        )
        engine = self._engines.create(slot, profile, str(model_id))
        runner = TurnRunner(
            slot=slot,
            engine=engine,
            spec=spec,
            system_prompt=system_prompt,
            assembler=assembler,
            tools=self._tools,
            trace_sink=self._trace_sink,
            input_sink=self._input_sink,
            clock=self._clock,
        )
        # 요약은 같은 자리의 모델로 만듭니다. 요약의 길이는 컨텍스트의 대화 요약 예산을 따릅니다.
        summarizer = ConversationSummarizer(
            engine=engine,
            prompt=load_piece(_SUMMARY_PIECE, spec.compression.prompt),
            max_tokens=spec.context.conversation_summary,
        )
        # 기억할 사실도 같은 자리의 모델로 뽑습니다.
        fact_extractor = FactExtractor(
            engine=engine,
            prompt=load_piece(_FACT_EXTRACTION_PIECE, spec.memory.extraction_prompt),
            max_facts=spec.memory.max_facts_per_turn,
            max_characters=spec.memory.max_fact_characters,
            max_tokens=spec.memory.extraction_max_tokens,
        )
        # 화면을 읽는 일도 같은 자리의 모델에 맡깁니다(시각 자리는 이 자리와 모델을 함께 씁니다).
        screen_reader = ScreenReader(
            engine=engine,
            prompt=load_piece(_SCREEN_READING_PIECE, spec.vision.reading_prompt),
            max_tokens=spec.vision.answer_max_tokens,
        )
        screen_operator = ScreenOperator(
            engine=engine,
            prompt=load_piece(_SCREEN_CONTROL_PIECE, spec.vision.control_prompt),
            max_tokens=spec.vision.control_max_tokens,
            recent_steps=spec.vision.control_recent_steps,
        )
        # 그림 파일과 스캔한 문서의 글을 옮겨 적는 일도 같은 자리의 모델에 맡깁니다(VI-03).
        document_reader = DocumentReader(
            engine=engine,
            prompt=load_piece(_DOCUMENT_READING_PIECE, spec.vision.document_prompt),
            max_tokens=spec.vision.document_max_tokens,
        )
        # 긴 답을 말로 줄이는 일도 같은 자리의 모델에 맡깁니다.
        spoken_summarizer = SpokenSummarizer(
            engine=engine,
            prompt=load_piece(_SPOKEN_SUMMARY_PIECE, spec.speech.summary_prompt),
            max_tokens=spec.speech.summary_max_tokens,
            max_answer_characters=spec.speech.summary_max_answer_characters,
        )
        return SlotRuntime(
            slot=slot,
            model_id=model_id,
            model_name=model_name,
            profile=profile,
            spec=spec,
            assembler=assembler,
            runner=runner,
            summarizer=summarizer,
            fact_extractor=fact_extractor,
            counter=counter,
            screen_reader=screen_reader,
            screen_operator=screen_operator,
            document_reader=document_reader,
            spoken_summarizer=spoken_summarizer,
        )

    async def get(self, slot: str) -> SlotRuntime:
        """
        자리의 실행 구성을 내줍니다.

        @param slot: 자리 이름
        @raises SlotEmptyError 자리에 쓸 수 있는 모델이 없을 때
        """
        async with session_scope(self._session_factory) as session:
            # 지금의 운영 모드에서 이 자리에 꽂힌 모델을 읽습니다.
            stored_mode = await SettingsRepository(session).get(OPERATING_MODE_SETTING_KEY)
            mode = parse_operating_mode(stored_mode)
            assignment = await ModelsRepository(session).get_slot(mode, slot)
        self.operating_mode = mode

        model = assignment.model
        if model is None or model.status != ModelStatus.AVAILABLE.value:
            raise SlotEmptyError(slot)

        # 배정이 그대로면 앞서 조립한 구성을 다시 씁니다.
        key = (model.id, assignment.profile_id)
        cached = self._cache.get(slot)
        if cached is not None and cached[0] == key:
            return cached[1]

        runtime = self._build(slot, model.id, model.name, assignment.profile_id)
        self._cache[slot] = (key, runtime)
        return runtime

    async def engine_state(self, runtime: SlotRuntime) -> EngineState:
        """자리의 추론 서버에 배정된 모델이 올라가 있는지 봅니다."""
        return await self._engines.state(runtime.slot, str(runtime.model_id))
