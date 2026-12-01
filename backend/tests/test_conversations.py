"""
@file test_conversations.py
@description 대화 API(SVC-CONV)를 실제 PostgreSQL과 대본대로 답하는 엔진으로 확인합니다.
@module backend.tests.test_conversations
"""

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import aclosing
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.chat_engines import EngineState
from backend.app.repositories.turn_trace_repository import TurnTraceRepository
from backend.app.schemas.conversations import TurnRequestBody
from backend.app.services.conversation_service import ConversationService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.context.assembler import ContextAssembler
from harness.engines.errors import EngineUnavailableError
from harness.engines.ports import ChatEngine
from harness.engines.profile import ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.loop.trace import TurnOutcome
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.conversations import ConversationRow
from shared.db.tables.models import ModelRow
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


class _ScriptedEngines:
    """대본대로 답하는 엔진을 내주는 시험용 어댑터."""

    def __init__(self, scripts: Sequence[Script] = ()) -> None:
        self.scripts = list(scripts)
        self.engine_state = EngineState.READY
        self.created: list[tuple[str, str, str]] = []
        self.engines: list[ScriptedEngine] = []

    def create(self, slot: str, profile: ModelProfile, model_alias: str) -> ChatEngine:
        self.created.append((slot, profile.id, model_alias))
        engine = ScriptedEngine(profile, self.scripts)
        # 대본 목록을 함께 써서, 엔진을 새로 만들어도 남은 대본을 이어 씁니다.
        engine.scripts = self.scripts
        self.engines.append(engine)
        return engine

    async def state(self, slot: str, model_alias: str) -> EngineState:
        return self.engine_state

    async def aclose(self) -> None:
        return None


async def _assign_model(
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


async def _clear_slot(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        await ModelsRepository(session).assign_slot(
            OperatingMode.NORMAL, "chat_main", None, budget={}
        )


def _parse_events(body: str) -> list[dict[str, Any]]:
    """사건 스트림의 글을 사건 목록으로 바꿉니다."""
    events: list[dict[str, Any]] = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        payload = json.loads(lines["data"])
        assert payload["type"] == lines["event"]
        events.append(payload)
    return events


@pytest.fixture
def engines() -> _ScriptedEngines:
    return _ScriptedEngines()


@pytest.fixture
def app(db_engine: AsyncEngine, engines: _ScriptedEngines) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, chat_engines=engines)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _new_conversation(client: httpx.AsyncClient) -> str:
    response = await client.post("/conversations")
    assert response.status_code == 201
    return str(response.json()["id"])


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        response = await anonymous.get("/conversations")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "service_token_invalid"


async def test_turn_streams_answer_and_saves_conversation(
    client: httpx.AsyncClient, engines: _ScriptedEngines, db_engine: AsyncEngine
) -> None:
    model_id = await _assign_model(db_engine)
    engines.scripts.extend([text_script("안녕하세요. ", "무엇을 도와드릴까요?")])
    conversation_id = await _new_conversation(client)

    response = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "안녕, 프라이데이"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _parse_events(response.text)
    assert [event["type"] for event in events] == [
        "turn.started",
        "answer.delta",
        "answer.delta",
        "turn.completed",
    ]
    assert events[0]["turn_index"] == 0
    completed = events[-1]
    assert completed["outcome"] == "completed"
    assert completed["user_message"]["text"] == "안녕, 프라이데이"
    assert completed["assistant_message"]["text"] == "안녕하세요. 무엇을 도와드릴까요?"
    assert engines.created == [("chat_main", "qwen-3.8", str(model_id))]

    # 저장된 대화: 화면에는 블록을 뺀 글만 보이고, 제목은 첫 말에서 만듭니다.
    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert [(item["role"], item["text"]) for item in messages["items"]] == [
        ("user", "안녕, 프라이데이"),
        ("assistant", "안녕하세요. 무엇을 도와드릴까요?"),
    ]
    assert messages["conversation"]["title"] == "안녕, 프라이데이"
    assert "<situation>" not in response.text

    # 실행 기록도 남습니다.
    async with session_scope(create_session_factory(db_engine)) as session:
        trace = await TurnTraceRepository(session).get(events[0]["turn_id"])
    assert trace is not None
    assert trace.outcome is TurnOutcome.COMPLETED
    assert trace.conversation_id == conversation_id


async def test_second_turn_sees_the_first_turn(
    client: httpx.AsyncClient, engines: _ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await _assign_model(db_engine)
    engines.scripts.extend(
        [text_script("보리라는 이름이 귀엽네요."), text_script("보리라고 하셨어요.")]
    )
    conversation_id = await _new_conversation(client)

    await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "우리 고양이 이름은 보리야"}
    )
    second = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "걔 이름이 뭐라고 했지?"}
    )

    events = _parse_events(second.text)
    assert events[0]["turn_index"] == 1
    sent = engines.engines[-1].requests[-1].messages
    texts = [message.plain_text for message in sent[1:]]
    assert texts == [
        "우리 고양이 이름은 보리야",
        "보리라는 이름이 귀엽네요.",
        "걔 이름이 뭐라고 했지?",
    ]
    # 지난 입력의 상황 정보는 기록에 그대로 남아 다시 보내집니다(앞부분 재사용).
    assert "<situation>" in sent[1].text


async def test_turn_is_refused_before_streaming_when_not_ready(
    client: httpx.AsyncClient, engines: _ScriptedEngines, db_engine: AsyncEngine
) -> None:
    conversation_id = await _new_conversation(client)
    missing = await client.post(f"/conversations/{uuid.uuid4()}/turns", json={"text": "안녕"})
    blank = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "   "})

    await _clear_slot(db_engine)
    empty_slot = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    await _assign_model(db_engine)
    engines.engine_state = EngineState.LOADING
    loading = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})
    engines.engine_state = EngineState.DOWN
    down = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "conversation_not_found")
    assert (blank.status_code, blank.json()["error"]["code"]) == (422, "validation_failed")
    assert (empty_slot.status_code, empty_slot.json()["error"]["code"]) == (409, "slot_empty")
    assert (loading.status_code, loading.json()["error"]["code"]) == (503, "engine_loading")
    assert (down.status_code, down.json()["error"]["code"]) == (503, "engine_unavailable")


async def test_engine_failure_during_turn_keeps_the_users_words(
    client: httpx.AsyncClient, engines: _ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await _assign_model(db_engine)
    engines.scripts.append(EngineUnavailableError("접속 실패"))
    conversation_id = await _new_conversation(client)

    response = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    completed = _parse_events(response.text)[-1]
    assert (completed["outcome"], completed["stop_reason"]) == ("failed", "engine_unavailable")
    assert completed["assistant_message"] is None
    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert [item["role"] for item in messages["items"]] == ["user"]


async def test_model_without_profile_uses_default_profile(
    client: httpx.AsyncClient, engines: _ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await _assign_model(db_engine, profile_id=None)
    engines.scripts.append(text_script("네, 말씀하세요."))
    conversation_id = await _new_conversation(client)

    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    assert engines.created[-1][1] == "default"


async def test_switching_the_slot_model_rebuilds_the_runtime(
    client: httpx.AsyncClient, engines: _ScriptedEngines, db_engine: AsyncEngine
) -> None:
    first_model = await _assign_model(db_engine, profile_id="gemma-4")
    engines.scripts.extend([text_script("첫 모델이에요."), text_script("둘째 모델이에요.")])
    conversation_id = await _new_conversation(client)
    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "누구야?"})

    second_model = await _assign_model(db_engine, profile_id="qwen-3.8")
    response = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "누구야?"}
    )

    assert [(profile, alias) for _, profile, alias in engines.created] == [
        ("gemma-4", str(first_model)),
        ("qwen-3.8", str(second_model)),
    ]
    assert _parse_events(response.text)[-1]["assistant_message"]["text"] == "둘째 모델이에요."


async def test_stopped_turn_saves_the_partial_answer(
    app: FastAPI, engines: _ScriptedEngines, db_engine: AsyncEngine, client: httpx.AsyncClient
) -> None:
    await _assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다."))
    conversation_id = await _new_conversation(client)
    service: ConversationService = app.state.conversation_service
    turn = await service.prepare_turn(
        uuid.UUID(conversation_id), TurnRequestBody(text="길게 말해 줘")
    )

    # 첫 문장을 받고 그만둡니다(멈춤 단추나 창 닫기와 같습니다).
    async with aclosing(service.run_turn(turn)) as events:
        async for event in events:
            if event.type == "answer.delta":
                break

    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert [(item["role"], item["text"], item["interrupted"]) for item in messages["items"]] == [
        ("user", "길게 말해 줘", False),
        ("assistant", "첫 문장입니다. ", True),
    ]
    async with session_scope(create_session_factory(db_engine)) as session:
        trace = await TurnTraceRepository(session).get(turn.turn_id)
    assert trace is not None
    assert trace.outcome is TurnOutcome.CANCELLED
    # 멈춘 뒤에는 같은 대화에서 다시 말할 수 있습니다.
    engines.scripts.append(text_script("네."))
    again = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "그만"})
    assert again.status_code == 200


async def test_conversations_are_listed_and_deleted(client: httpx.AsyncClient) -> None:
    conversation_id = await _new_conversation(client)

    listed = (await client.get("/conversations", params={"limit": 100})).json()
    deleted = await client.delete(f"/conversations/{conversation_id}")
    again = await client.delete(f"/conversations/{conversation_id}")
    messages = await client.get(f"/conversations/{conversation_id}/messages")

    assert conversation_id in [item["id"] for item in listed["items"]]
    assert deleted.status_code == 204
    assert again.status_code == 404
    assert messages.status_code == 404


def _shrink_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """최근 대화의 자리를 30토큰, 메시지 하나를 10토큰으로 바꿔, 두 턴만에 자리가 넘치게 합니다."""
    monkeypatch.setattr(ContextAssembler, "recent_capacity", lambda _self: 30)
    monkeypatch.setattr(ContextAssembler, "message_tokens", lambda _self, _message: 10)


async def _say(client: httpx.AsyncClient, app: FastAPI, conversation_id: str, text: str) -> None:
    """한 턴을 돌리고, 답 뒤에 도는 요약 작업이 끝나기를 기다립니다."""
    response = await client.post(f"/conversations/{conversation_id}/turns", json={"text": text})
    assert _parse_events(response.text)[-1]["outcome"] == "completed"
    service: ConversationService = app.state.conversation_service
    await service.drain()


async def _summary_state(db_engine: AsyncEngine, conversation_id: str) -> tuple[str | None, int]:
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        row = await session.get(ConversationRow, uuid.UUID(conversation_id))
        assert row is not None
        return row.summary, row.summarized_turns


async def test_old_turns_are_folded_into_a_summary_after_the_answer(
    client: httpx.AsyncClient,
    app: FastAPI,
    engines: _ScriptedEngines,
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _shrink_context(monkeypatch)
    await _assign_model(db_engine)
    engines.scripts.extend(
        [
            text_script("네, 일곱 시로 맞췄습니다."),
            text_script("네, 꺼 두었습니다."),
            text_script("- 알람을 아침 일곱 시로 맞춤"),
            text_script("일곱 시입니다."),
        ]
    )
    conversation_id = await _new_conversation(client)

    # 첫 턴 뒤에는 자리가 남아 요약하지 않습니다.
    await _say(client, app, conversation_id, "알람을 아침 일곱 시로 맞춰 줘")
    assert await _summary_state(db_engine, conversation_id) == (None, 0)

    # 둘째 턴 뒤에 자리가 넘쳐, 첫 턴을 요약으로 접습니다.
    await _say(client, app, conversation_id, "거실 불도 꺼 줘")
    assert await _summary_state(db_engine, conversation_id) == ("- 알람을 아침 일곱 시로 맞춤", 1)
    summary_request = engines.engines[0].requests[2]
    assert "사용자: 알람을 아침 일곱 시로 맞춰 줘" in summary_request.messages[1].text
    assert "거실 불도 꺼 줘" not in summary_request.messages[1].text

    # 셋째 턴에는 요약과, 접지 않은 둘째 턴만 보냅니다.
    await _say(client, app, conversation_id, "알람이 몇 시였지?")
    request = engines.engines[0].requests[3]
    system_text = request.messages[0].text
    assert "## 지금까지의 대화 요약\n- 알람을 아침 일곱 시로 맞춤" in system_text
    sent = "\n".join(message.plain_text for message in request.messages[1:])
    assert "거실 불도 꺼 줘" in sent
    assert "알람을 아침 일곱 시로 맞춰 줘" not in sent

    # 화면에는 접은 턴도 그대로 보입니다.
    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert len(messages["items"]) == 6


async def test_failed_summary_keeps_the_conversation_going(
    client: httpx.AsyncClient,
    app: FastAPI,
    engines: _ScriptedEngines,
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _shrink_context(monkeypatch)
    await _assign_model(db_engine)
    engines.scripts.extend(
        [
            text_script("네."),
            text_script("네, 알겠습니다."),
            EngineUnavailableError("연결 실패"),
            text_script("네, 말씀하세요."),
        ]
    )
    conversation_id = await _new_conversation(client)

    await _say(client, app, conversation_id, "첫 말")
    await _say(client, app, conversation_id, "둘째 말")

    # 요약에 실패하면 접지 않고, 다음 턴은 그대로 돕니다.
    assert await _summary_state(db_engine, conversation_id) == (None, 0)
    await _say(client, app, conversation_id, "셋째 말")
