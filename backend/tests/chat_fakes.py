"""
@file chat_fakes.py
@description 대화와 기억 테스트가 함께 쓰는 시험용 엔진 어댑터와 모델 등록 도우미입니다.
@module backend.tests.chat_fakes
"""

import uuid
from collections.abc import AsyncGenerator, Sequence

from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.ports.chat_engines import EngineState
from harness.engines.ports import ChatEngine, ChatRequest, EngineEvent
from harness.engines.profile import ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.prompts.loader import load_piece
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.models import ModelRow
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode

_FACT_PROMPT = load_piece("fact_extraction", "v1")
_NO_FACTS = text_script("[]")


class _RoutingEngine(ScriptedEngine):
    """
    대본대로 답하되, 사실 추출 요청은 따로 둔 대본으로 답하는 엔진.

    사실 추출은 답을 보낸 뒤에 따로 돌아 다음 턴과 순서가 섞일 수 있으므로, 대화의 대본과 나눕니다.
    """

    def __init__(
        self, profile: ModelProfile, scripts: list[Script], fact_scripts: list[Script]
    ) -> None:
        super().__init__(profile, scripts)
        # 목록을 함께 써서, 엔진을 새로 만들어도 남은 대본을 이어 씁니다.
        self.scripts = scripts
        self.fact_scripts = fact_scripts
        self.fact_requests: list[ChatRequest] = []

    async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
        is_fact_request = request.messages[0].plain_text == _FACT_PROMPT
        if not is_fact_request:
            async for event in super().stream_chat(request):
                yield event
            return

        # 사실 추출: 대본이 없으면 기억할 것이 없다고 답합니다.
        self.fact_requests.append(request)
        script = self.fact_scripts.pop(0) if self.fact_scripts else _NO_FACTS
        if isinstance(script, Exception):
            raise script
        for event in script:
            yield event


class ScriptedEngines:
    """대본대로 답하는 엔진을 내주는 시험용 어댑터."""

    def __init__(self, scripts: Sequence[Script] = ()) -> None:
        self.scripts = list(scripts)
        self.fact_scripts: list[Script] = []
        self.engine_state = EngineState.READY
        self.created: list[tuple[str, str, str]] = []
        self.engines: list[_RoutingEngine] = []

    def create(self, slot: str, profile: ModelProfile, model_alias: str) -> ChatEngine:
        self.created.append((slot, profile.id, model_alias))
        engine = _RoutingEngine(profile, self.scripts, self.fact_scripts)
        self.engines.append(engine)
        return engine

    async def state(self, slot: str, model_alias: str) -> EngineState:
        return self.engine_state

    async def aclose(self) -> None:
        return None


async def assign_model(
    db_engine: AsyncEngine, *, profile_id: str | None = "qwen-3.8", slot: str = "chat_main"
) -> uuid.UUID:
    """사용 가능한 모델 하나를 등록하고 자리에 꽂습니다."""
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
        await repository.assign_slot(OperatingMode.NORMAL, slot, model.id, budget={})
        return model.id
