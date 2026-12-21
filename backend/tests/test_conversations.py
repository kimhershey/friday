"""
@file test_conversations.py
@description 대화 API(SVC-CONV)를 실제 PostgreSQL과 대본대로 답하는 엔진으로 확인합니다.
@module backend.tests.test_conversations
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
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
from backend.app.services.voice_session_service import VoiceSessionService
from backend.tests.chat_fakes import ScriptedEngines, assign_model, clear_slot
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.context.assembler import ContextAssembler
from harness.engines.errors import EngineUnavailableError
from harness.engines.scripted import text_script
from harness.loop.trace import TurnOutcome
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.conversations import ConversationRow
from shared.domain.operating_mode import OPERATING_MODE_SETTING_KEY, OperatingMode
from shared.domain.voice import VoiceState
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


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
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def app(db_engine: AsyncEngine, engines: ScriptedEngines) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, chat_engines=engines)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client
    # 답 뒤에 도는 일(요약, 기억)이 DB를 닫기 전에 끝나게 합니다.
    await app.state.conversation_service.drain()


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


async def test_turn_shows_thinking_on_the_mark_until_the_answer_starts(
    app: FastAPI, client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    engines.scripts.extend([text_script("네. ", "알겠습니다.")])
    conversation_id = await _new_conversation(client)
    service: ConversationService = app.state.conversation_service
    voice: VoiceSessionService = app.state.voice_session_service
    turn = await service.prepare_turn(uuid.UUID(conversation_id), TurnRequestBody(text="안녕"))

    # 사건마다 그 순간의 음성 상태를 적습니다.
    seen: list[tuple[str, VoiceState]] = []
    async with aclosing(service.run_turn(turn)) as events:
        async for event in events:
            seen.append((event.type, voice.status.state))

    # 호스트 에이전트가 없으므로 평소에는 쓸 수 없는 상태이고, 답의 첫 글자 전까지만 생각하는 중입니다.
    assert seen == [
        ("turn.started", VoiceState.THINKING),
        ("answer.delta", VoiceState.UNAVAILABLE),
        ("answer.delta", VoiceState.UNAVAILABLE),
        ("turn.completed", VoiceState.UNAVAILABLE),
    ]


async def test_turn_streams_answer_and_saves_conversation(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    model_id = await assign_model(db_engine)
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
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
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
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    conversation_id = await _new_conversation(client)
    missing = await client.post(f"/conversations/{uuid.uuid4()}/turns", json={"text": "안녕"})
    blank = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "   "})

    await clear_slot(db_engine)
    empty_slot = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    await assign_model(db_engine)
    engines.engine_state = EngineState.LOADING
    loading = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})
    engines.engine_state = EngineState.DOWN
    down = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "conversation_not_found")
    assert (blank.status_code, blank.json()["error"]["code"]) == (422, "validation_failed")
    assert (empty_slot.status_code, empty_slot.json()["error"]["code"]) == (409, "slot_empty")
    assert (loading.status_code, loading.json()["error"]["code"]) == (503, "engine_loading")
    assert (down.status_code, down.json()["error"]["code"]) == (503, "engine_unavailable")


async def _set_operating_mode(db_engine: AsyncEngine, mode: OperatingMode | None) -> None:
    """작업 실행기가 하듯 운영 모드를 적습니다. None이면 지웁니다."""
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        if mode is None:
            await settings.delete(OPERATING_MODE_SETTING_KEY)
        else:
            await settings.set(OPERATING_MODE_SETTING_KEY, mode.value)


async def test_turn_follows_the_operating_mode_the_scheduler_set(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    conversation_id = await _new_conversation(client)
    path = f"/conversations/{conversation_id}/turns"
    await clear_slot(db_engine, mode=OperatingMode.YIELD)
    await _set_operating_mode(db_engine, OperatingMode.YIELD)
    try:
        # 양보 모드의 자리가 비어 있으면, 일반 모드에 모델이 있어도 양보하는 중이라고 알립니다(NF-03).
        yielded = await client.post(path, json={"text": "안녕"})

        # 양보 모드의 자리에 작은 모델을 꽂으면 그 모델이 답합니다.
        small_model_id = await assign_model(db_engine, mode=OperatingMode.YIELD)
        engines.scripts.extend([text_script("네, 안녕하세요.")])
        answered = await client.post(path, json={"text": "안녕"})
    finally:
        await clear_slot(db_engine, mode=OperatingMode.YIELD)
        await _set_operating_mode(db_engine, None)

    assert (yielded.status_code, yielded.json()["error"]["code"]) == (409, "gpu_yielded")
    assert answered.status_code == 200
    assert _parse_events(answered.text)[-1]["type"] == "turn.completed"
    assert engines.created[-1][2] == str(small_model_id)
    # 모델에 알리는 상황 정보에도 지금의 모드가 적힙니다.
    assert "양보" in engines.engines[-1].requests[-1].messages[-1].text


async def test_engine_failure_during_turn_keeps_the_users_words(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    # 턴 실행기가 한 번 다시 부르므로, 두 번 모두 접속하지 못하게 합니다.
    engines.scripts.extend([EngineUnavailableError("접속 실패")] * 2)
    conversation_id = await _new_conversation(client)

    response = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    completed = _parse_events(response.text)[-1]
    assert (completed["outcome"], completed["stop_reason"]) == ("failed", "engine_unavailable")
    assert completed["assistant_message"] is None
    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert [item["role"] for item in messages["items"]] == ["user"]


async def test_model_without_profile_uses_default_profile(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine, profile_id=None)
    engines.scripts.append(text_script("네, 말씀하세요."))
    conversation_id = await _new_conversation(client)

    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    assert engines.created[-1][1] == "default"


async def test_switching_the_slot_model_rebuilds_the_runtime(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    first_model = await assign_model(db_engine, profile_id="gemma-4")
    engines.scripts.extend([text_script("첫 모델이에요."), text_script("둘째 모델이에요.")])
    conversation_id = await _new_conversation(client)
    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "누구야?"})

    second_model = await assign_model(db_engine, profile_id="qwen-3.8")
    response = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "누구야?"}
    )

    assert [(profile, alias) for _, profile, alias in engines.created] == [
        ("gemma-4", str(first_model)),
        ("qwen-3.8", str(second_model)),
    ]
    assert _parse_events(response.text)[-1]["assistant_message"]["text"] == "둘째 모델이에요."


async def test_stopped_turn_stays_answering_until_it_is_saved(
    app: FastAPI,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await assign_model(db_engine)
    engines.scripts.extend([text_script("첫 문장입니다. ", "둘째 문장입니다."), text_script("네.")])
    conversation_id = await _new_conversation(client)
    service: ConversationService = app.state.conversation_service
    turn = await service.prepare_turn(uuid.UUID(conversation_id), TurnRequestBody(text="말해 줘"))
    # 저장이 오래 걸리게 붙잡아 둡니다.
    reached, gate = asyncio.Event(), asyncio.Event()
    save_turn = service._save_turn

    async def slow_save(*args: Any, **kwargs: Any) -> Any:
        reached.set()
        await gate.wait()
        return await save_turn(*args, **kwargs)

    monkeypatch.setattr(service, "_save_turn", slow_save)

    async def consume() -> None:
        async with aclosing(service.run_turn(turn)) as events:
            async for event in events:
                if event.type == "answer.delta":
                    break

    # 첫 문장에서 멈추고, 저장을 기다리는 사이에 받는 쪽이 한 번 더 취소됩니다(연결이 끊길 때 그렇습니다).
    running = asyncio.create_task(consume())
    async with asyncio.timeout(5.0):
        await reached.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    # 저장이 끝나기 전에는 답하는 중으로 알리고, 다음 턴을 받지 않습니다.
    path = f"/conversations/{conversation_id}"
    try:
        listing = (await client.get(f"{path}/messages")).json()
        refused = await client.post(f"{path}/turns", json={"text": "그다음은?"})
    finally:
        gate.set()
    assert (listing["answering"], listing["items"]) == (True, [])
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "conversation_busy")
    await service.drain()

    listing = (await client.get(f"{path}/messages")).json()
    assert listing["answering"] is False
    assert [(item["role"], item["interrupted"]) for item in listing["items"]] == [
        ("user", False),
        ("assistant", True),
    ]
    assert (await client.post(f"{path}/turns", json={"text": "그다음은?"})).status_code == 200


async def test_stopped_turn_saves_the_partial_answer(
    app: FastAPI, engines: ScriptedEngines, db_engine: AsyncEngine, client: httpx.AsyncClient
) -> None:
    await assign_model(db_engine)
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
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _shrink_context(monkeypatch)
    await assign_model(db_engine)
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
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _shrink_context(monkeypatch)
    await assign_model(db_engine)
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
