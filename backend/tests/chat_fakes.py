"""
@file chat_fakes.py
@description 대화와 기억 테스트가 함께 쓰는 시험용 엔진 어댑터와 모델 등록 도우미입니다.
@module backend.tests.chat_fakes
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator, Sequence

from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.ports.chat_engines import EngineState
from harness.engines.errors import EngineUnavailableError
from harness.engines.ports import (
    ChatEngine,
    ChatRequest,
    EngineEvent,
    Finished,
    FinishReason,
    TextDelta,
    ToolCallDelta,
)
from harness.engines.profile import ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.loop.turn_runner import NO_ACTION_TOOL
from harness.prompts.loader import load_piece
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.models import ModelRow
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode

_FACT_PROMPT = load_piece("fact_extraction", "v1")
_NO_FACTS = text_script("[]")
_SPOKEN_SUMMARY_PROMPT = load_piece("spoken_summary", "v1")
# 도구 실행 단계의 대본이 없을 때의 답: '할 일 없음'을 골라 먼저 낸 답을 그대로 둡니다.
_NO_ACTION: Script = [
    ToolCallDelta(index=0, id="call_no_action", name=NO_ACTION_TOOL.name, arguments="{}"),
    Finished(reason=FinishReason.TOOL_CALLS),
]


class _RoutingEngine(ScriptedEngine):
    """
    대본대로 답하되, 사실 추출 요청, 도구 실행 단계, 긴 답을 말로 줄이는 요청은 따로 둔 대본으로 답하는 엔진.

    사실 추출은 답을 보낸 뒤에 따로 돌아 다음 턴과 순서가 섞일 수 있으므로, 대화의 대본과 나눕니다.
    도구 실행 단계(`ChatRequest.require_tool`)는 답의 말씨("맞췄습니다", "적어 둘게요")에 따라 불리므로,
    대화의 대본을 쓰지 않습니다. 따로 둔 대본이 없으면 '할 일 없음'을 고른 것으로 답합니다.
    긴 답을 말로 줄이는 요청도 대화의 대본을 쓰지 않게 나눕니다.
    """

    def __init__(
        self,
        profile: ModelProfile,
        scripts: list[Script],
        fact_scripts: list[Script],
        holds: list["AnswerHold"],
        tool_step_scripts: list[Script],
        summary_scripts: list[Script],
        summary_requests: list[ChatRequest],
        summary_holds: list["AnswerHold"],
    ) -> None:
        super().__init__(profile, scripts)
        # 목록을 함께 써서, 엔진을 새로 만들어도 남은 대본을 이어 씁니다.
        self.scripts = scripts
        self.fact_scripts = fact_scripts
        self.fact_requests: list[ChatRequest] = []
        self.summary_scripts = summary_scripts
        self.summary_requests = summary_requests
        self.tool_step_scripts = tool_step_scripts
        self.tool_step_requests: list[ChatRequest] = []
        self._holds = holds
        self._summary_holds = summary_holds

    async def _summarize(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
        """긴 답을 말로 줄이는 요청에 답합니다. 대본이 없으면 줄이지 못한 것으로 답합니다."""
        self.summary_requests.append(request)
        hold = self._summary_holds.pop(0) if self._summary_holds else None
        if hold is not None:
            hold.reached.set()
            await hold.release.wait()
        if not self.summary_scripts:
            raise EngineUnavailableError("줄인 말의 대본이 없습니다")
        script = self.summary_scripts.pop(0)
        if isinstance(script, Exception):
            raise script
        for event in script:
            yield event

    async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
        if request.messages[0].plain_text == _SPOKEN_SUMMARY_PROMPT:
            async for event in self._summarize(request):
                yield event
            return
        # 도구 실행 단계: 대본이 없으면 할 일이 없다고 답합니다.
        if request.require_tool:
            self.tool_step_requests.append(request)
            step = self.tool_step_scripts.pop(0) if self.tool_step_scripts else _NO_ACTION
            if isinstance(step, Exception):
                raise step
            for event in step:
                yield event
            return

        is_fact_request = request.messages[0].plain_text == _FACT_PROMPT
        if not is_fact_request:
            hold = self._holds.pop(0) if self._holds else None
            sent_chunks = 0
            async for event in super().stream_chat(request):
                # 정한 수만큼 글 조각을 보낸 뒤에는 풀어 줄 때까지 멈춥니다.
                if hold is not None and sent_chunks == hold.after_chunks:
                    hold.reached.set()
                    await hold.release.wait()
                if isinstance(event, TextDelta):
                    sent_chunks += 1
                yield event
            return

        # 사실 추출: 대본이 없으면 기억할 것이 없다고 답합니다.
        self.fact_requests.append(request)
        script = self.fact_scripts.pop(0) if self.fact_scripts else _NO_FACTS
        if isinstance(script, Exception):
            raise script
        for event in script:
            yield event


class AnswerHold:
    """
    답을 만드는 도중에 멈춰 세우는 장치. 답하는 중에 일어나는 일(끼어들기, 정지)을 시험할 때 씁니다.

    @param after_chunks: 글 조각을 이만큼 보낸 뒤에 멈춥니다.
    """

    def __init__(self, after_chunks: int) -> None:
        self.after_chunks = after_chunks
        # 멈춘 자리에 닿으면 켜집니다.
        self.reached = asyncio.Event()
        # 켜면 나머지 답을 이어 보냅니다.
        self.release = asyncio.Event()


class ScriptedEngines:
    """대본대로 답하는 엔진을 내주는 시험용 어댑터."""

    def __init__(self, scripts: Sequence[Script] = ()) -> None:
        self.scripts = list(scripts)
        self.fact_scripts: list[Script] = []
        # 긴 답을 말로 줄이는 요청에 차례로 쓰는 대본과, 받은 요청. 대본이 없으면 줄이지 못합니다.
        self.summary_scripts: list[Script] = []
        self.summary_requests: list[ChatRequest] = []
        # 줄이는 요청을 답하기 전에 멈춰 세우는 장치.
        self.summary_holds: list[AnswerHold] = []
        # 도구 실행 단계(말로만 답했을 때 따로 부르는 호출)의 대본. 비어 있으면 '할 일 없음'으로 답합니다.
        self.tool_step_scripts: list[Script] = []
        # 대화 호출 순서대로 쓰는 멈춤 장치.
        self.holds: list[AnswerHold] = []
        self.engine_state = EngineState.READY
        self.created: list[tuple[str, str, str]] = []
        self.engines: list[_RoutingEngine] = []

    def create(self, slot: str, profile: ModelProfile, model_alias: str) -> ChatEngine:
        self.created.append((slot, profile.id, model_alias))
        engine = _RoutingEngine(
            profile,
            self.scripts,
            self.fact_scripts,
            self.holds,
            self.tool_step_scripts,
            self.summary_scripts,
            self.summary_requests,
            self.summary_holds,
        )
        self.engines.append(engine)
        return engine

    async def state(self, slot: str, model_alias: str) -> EngineState:
        return self.engine_state

    async def aclose(self) -> None:
        return None


async def assign_model(
    db_engine: AsyncEngine,
    *,
    profile_id: str | None = "qwen-3.8",
    slot: str = "chat_main",
    mode: OperatingMode = OperatingMode.NORMAL,
) -> uuid.UUID:
    """사용 가능한 모델 하나를 등록하고 그 운영 모드의 자리에 꽂습니다."""
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        repository = ModelsRepository(session)
        model = await repository.add(
            ModelRow(
                name=f"test-model-{uuid.uuid4().hex[:8]}",
                version="1",
                kind=ModelKind.CHAT.value,
                model_format=ModelFormat.GGUF.value,
                origin_kind=OriginKind.LOCAL_FILE.value,
                origin_ref="test.gguf",
                status=ModelStatus.AVAILABLE.value,
            )
        )
        if profile_id is not None:
            await repository.link_profile(model.id, profile_id)
        await repository.assign_slot(mode, slot, model.id, budget={})
        return model.id


async def clear_slot(
    db_engine: AsyncEngine, *, slot: str = "chat_main", mode: OperatingMode = OperatingMode.NORMAL
) -> None:
    """자리를 비웁니다. 모델이 정해지지 않은 상황을 만들 때 씁니다."""
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        await ModelsRepository(session).assign_slot(mode, slot, None, budget={})
