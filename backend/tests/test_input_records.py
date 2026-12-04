"""
@file test_input_records.py
@description 턴마다 남기는 입력 기록과 기록하지 않는 대화를 실제 PostgreSQL, 대본 엔진, 임시 Data Storage로 확인합니다(TR-07, TR-13).
@module backend.tests.test_input_records
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.services.feedback_service import FeedbackService
from backend.app.services.input_record_service import InputRecordService
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.engines.profile import GenerationDefaults
from harness.engines.scripted import text_script
from harness.loop.input_codec import decode_record, encode_record
from harness.loop.trace import TurnInputRecord
from harness.messages import (
    SENSITIVE_RESULT_PLACEHOLDER,
    MessageMeta,
    Role,
    ToolCall,
    assistant_message,
    system_message,
    tool_message,
    user_message,
)
from shared.config.settings import FeedbackSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.tables.conversations import MessageRow, TurnTraceRow
from shared.db.tables.feedback import FeedbackEventRow
from shared.db.tables.settings import SettingRow
from shared.feedback.sample_sync import SampleSynchronizer
from shared.logging.redaction import REDACTED, register_secret
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_SECRET = "frd-test-secret-value-0123456789"


async def _clear_settings(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(SettingRow).where(SettingRow.key.like("feedback.%")))


@pytest.fixture(autouse=True)
async def clean_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """피드백 설정은 모든 대화가 함께 쓰므로, 테스트마다 앞뒤로 비웁니다."""
    await _clear_settings(db_engine)
    yield
    await _clear_settings(db_engine)


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path)


@pytest.fixture
def app(db_engine: AsyncEngine, engines: ScriptedEngines, storage: LocalFileStorage) -> FastAPI:
    return create_app(
        build_test_settings(), engine=db_engine, chat_engines=engines, storage=storage
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client
    # 답 뒤에 도는 일(요약, 기억)이 DB를 닫기 전에 끝나게 합니다.
    await app.state.conversation_service.drain()


def _input_files(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "traces").rglob("*.json.gz"))


async def _new_conversation(client: httpx.AsyncClient) -> str:
    response = await client.post("/conversations")
    assert response.status_code == 201
    return str(response.json()["id"])


async def _say(
    client: httpx.AsyncClient,
    app: FastAPI,
    engines: ScriptedEngines,
    conversation_id: str,
    text: str,
) -> None:
    """대화에서 한 턴을 돌리고, 답 뒤의 일이 끝나기를 기다립니다."""
    engines.scripts.append(text_script("네, 알겠습니다."))
    response = await client.post(f"/conversations/{conversation_id}/turns", json={"text": text})
    assert response.status_code == 200
    await app.state.conversation_service.drain()


async def _traces(db_engine: AsyncEngine, conversation_id: str) -> list[TurnTraceRow]:
    async with session_scope(create_session_factory(db_engine)) as session:
        statement = (
            select(TurnTraceRow)
            .where(TurnTraceRow.conversation_id == uuid.UUID(conversation_id))
            .order_by(TurnTraceRow.started_at)
        )
        return list((await session.execute(statement)).scalars().all())


async def _answer_id(client: httpx.AsyncClient, conversation_id: str) -> str:
    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()["items"]
    answers = [item for item in messages if item["role"] == "assistant"]
    return str(answers[-1]["id"])


def _later_service(
    db_engine: AsyncEngine, storage: LocalFileStorage, *, days: int
) -> InputRecordService:
    """지금보다 며칠 뒤의 시계를 가진 입력 기록 서비스. 보관 기한이 지난 뒤를 흉내 냅니다."""
    session_factory = create_session_factory(db_engine)
    later = datetime.now(UTC) + timedelta(days=days)
    return InputRecordService(
        session_factory=session_factory,
        storage=storage,
        feedback=FeedbackService(session_factory=session_factory, collection_default=True),
        settings=FeedbackSettings(_env_file=None),
        now=lambda: later,
    )


# ── 저장하는 모양 ────────────────────────────────────────────


def test_a_record_survives_encoding_and_hides_secrets() -> None:
    register_secret(_SECRET)
    record = TurnInputRecord(
        turn_id="t1",
        conversation_id=str(uuid.uuid4()),
        turn_index=3,
        messages=(system_message("너는 프라이데이다."), user_message(f"열쇠는 {_SECRET} 이야")),
        generation=GenerationDefaults(),
    )

    restored = decode_record(encode_record(record))

    assert restored.turn_index == 3
    assert restored.messages[0] == record.messages[0]
    assert restored.messages[1].plain_text == f"열쇠는 {REDACTED} 이야"


def test_a_broken_file_is_reported_as_unreadable() -> None:
    with pytest.raises(ValueError, match="입력 기록"):
        decode_record(b"not a gzip file")


# ── 턴마다 남기기 (TR-07) ───────────────────────────────────────


async def test_each_turn_leaves_the_input_it_sent_to_the_model(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    conversation_id = await _new_conversation(client)

    await _say(client, app, engines, conversation_id, "안녕")
    await _say(client, app, engines, conversation_id, "오늘 뭐 하지?")

    traces = await _traces(db_engine, conversation_id)
    assert [trace.turn_index for trace in traces] == [0, 1]
    # DB에는 저장 키만 있고, 전문은 Data Storage에 있습니다.
    assert all(str(trace.input_key).startswith("traces/inputs/") for trace in traces)
    assert len(_input_files(tmp_path)) == 2

    record = await app.state.input_record_service.read(traces[1].turn_id)
    assert record is not None
    assert record.messages[0].role is Role.SYSTEM
    # 둘째 턴의 입력에는 지난 대화와 이번 말이 들어 있습니다.
    texts = [message.plain_text for message in record.messages]
    assert "안녕" in texts
    assert texts[-1] == "오늘 뭐 하지?"


async def test_sensitive_tool_results_are_not_kept_unless_the_switch_is_off(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    conversation_id = await _new_conversation(client)
    await _say(client, app, engines, conversation_id, "복사한 거 요약해 줘")
    [trace] = await _traces(db_engine, conversation_id)
    service: InputRecordService = app.state.input_record_service
    call = ToolCall(id="c1", name="read_clipboard", arguments={})
    record = TurnInputRecord(
        turn_id=trace.turn_id,
        conversation_id=conversation_id,
        turn_index=0,
        messages=(
            user_message("복사한 거 요약해 줘"),
            assistant_message("", tool_calls=(call,)),
            tool_message("c1", "통장 메모: 월세 날", meta=MessageMeta(sensitive=True)),
            tool_message("c2", "21:14"),
        ),
        generation=GenerationDefaults(),
    )

    # 1) 정한 적이 없으면 민감한 도구의 결과는 자리 표시로 남깁니다(TR-13).
    await service.record(record)
    kept = await service.read(trace.turn_id)
    assert kept is not None
    assert [message.plain_text for message in kept.messages[2:]] == [
        SENSITIVE_RESULT_PLACEHOLDER,
        "21:14",
    ]
    assert kept.messages[1].tool_calls == (call,)

    # 2) 사용자가 스위치를 끄면 그대로 남깁니다.
    await client.put("/feedback/settings", json={"exclude_sensitive_tools": False})
    await service.record(record)
    whole = await service.read(trace.turn_id)
    assert whole is not None
    assert whole.messages[2].plain_text == "통장 메모: 월세 날"


async def test_nothing_is_left_while_collection_is_off(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    await client.put("/feedback/settings", json={"collection": False})
    conversation_id = await _new_conversation(client)

    await _say(client, app, engines, conversation_id, "안녕")

    traces = await _traces(db_engine, conversation_id)
    # 수치만 담은 실행 기록은 남고, 입력의 전문은 남기지 않습니다.
    assert [trace.input_key for trace in traces] == [None]
    assert _input_files(tmp_path) == []


# ── 기록하지 않는 대화, 대화 지우기 (TR-13) ───────────────────────────


async def test_an_unrecorded_conversation_leaves_no_input_and_takes_no_feedback(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    conversation_id = await _new_conversation(client)
    await _say(client, app, engines, conversation_id, "기록해도 되는 말")
    assert len(_input_files(tmp_path)) == 1

    changed = await client.patch(f"/conversations/{conversation_id}", json={"recorded": False})
    await _say(client, app, engines, conversation_id, "기록하면 안 되는 말")

    assert changed.json()["recorded"] is False
    # 앞서 남긴 전문도 지우고, 새 턴의 것은 남기지 않습니다.
    assert _input_files(tmp_path) == []
    assert [trace.input_key for trace in await _traces(db_engine, conversation_id)] == [None, None]

    answer_id = await _answer_id(client, conversation_id)
    refused = await client.post(f"/messages/{answer_id}/feedback", json={"rating": "good"})
    listed = await client.get(f"/conversations/{conversation_id}/feedback")
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "feedback_collection_off",
    )
    assert (listed.json()["collection"], listed.json()["recorded"]) == (True, False)


async def test_recording_can_be_turned_back_on(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    conversation_id = await _new_conversation(client)
    await client.patch(f"/conversations/{conversation_id}", json={"recorded": False})
    await _say(client, app, engines, conversation_id, "기록하지 않는 말")

    changed = await client.patch(f"/conversations/{conversation_id}", json={"recorded": True})
    await _say(client, app, engines, conversation_id, "다시 기록하는 말")

    assert changed.json()["recorded"] is True
    assert len(_input_files(tmp_path)) == 1
    unknown = await client.patch(f"/conversations/{uuid.uuid4()}", json={"recorded": False})
    assert unknown.status_code == 404


async def test_deleting_a_conversation_deletes_its_traces_and_inputs(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    kept_id = await _new_conversation(client)
    deleted_id = await _new_conversation(client)
    await _say(client, app, engines, kept_id, "남길 대화")
    await _say(client, app, engines, deleted_id, "지울 대화")
    [deleted_trace] = await _traces(db_engine, deleted_id)

    response = await client.delete(f"/conversations/{deleted_id}")

    assert response.status_code == 204
    assert len(_input_files(tmp_path)) == 1
    async with session_scope(create_session_factory(db_engine)) as session:
        statement = select(func.count()).where(TurnTraceRow.turn_id == deleted_trace.turn_id)
        assert (await session.execute(statement)).scalar_one() == 0
    assert len(await _traces(db_engine, kept_id)) == 1


# ── 보관 기한 (TR-07) ─────────────────────────────────────────


async def _three_turns(
    app: FastAPI, client: httpx.AsyncClient, engines: ScriptedEngines
) -> tuple[str, list[dict[str, Any]]]:
    """턴 셋을 돌린 대화와 그 답들을 내줍니다."""
    conversation_id = await _new_conversation(client)
    for text in ("하나", "둘", "셋"):
        await _say(client, app, engines, conversation_id, text)
    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()["items"]
    return conversation_id, [item for item in messages if item["role"] == "assistant"]


async def test_inputs_past_the_retention_are_swept_unless_they_have_feedback(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    storage: LocalFileStorage,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    conversation_id, answers = await _three_turns(app, client, engines)
    # 첫 답은 평가를 남기고, 둘째 답은 남겼다가 거두고, 셋째 답은 그대로 둡니다.
    await client.post(f"/messages/{answers[0]['id']}/feedback", json={"rating": "good"})
    await client.post(f"/messages/{answers[1]['id']}/feedback", json={"rating": "bad"})
    await client.delete(f"/messages/{answers[1]['id']}/feedback")

    not_yet = await _later_service(db_engine, storage, days=13).sweep()
    assert not_yet == 0
    assert len(_input_files(tmp_path)) == 3

    swept = await _later_service(db_engine, storage, days=15).sweep()

    traces = await _traces(db_engine, conversation_id)
    assert swept >= 2
    # 피드백이 달린 첫 턴의 것만 남습니다.
    assert [trace.input_key is not None for trace in traces] == [True, False, False]
    assert len(_input_files(tmp_path)) == 1
    assert await app.state.input_record_service.read(traces[1].turn_id) is None
    assert await app.state.input_record_service.read(traces[0].turn_id) is not None


async def _auto_score(db_engine: AsyncEngine, message_id: str) -> None:
    """작업 실행기가 하듯, 답에 자동 신호의 점수를 덧붙이고 표본을 후보로 둡니다(TR-10)."""
    async with session_scope(create_session_factory(db_engine)) as session:
        answer = await session.get(MessageRow, uuid.UUID(message_id))
        assert answer is not None
        session.add(
            FeedbackEventRow(
                conversation_id=answer.conversation_id,
                turn_index=answer.turn_index,
                message_id=answer.id,
                kind="rating",
                score=0.7,
                origin="auto_signal",
                reason_tags=[],
                channel="auto",
                signals=["not_reasked"],
            )
        )
        await session.flush()
        await SampleSynchronizer().sync(session, answer)


async def test_an_auto_score_alone_does_not_keep_the_input_past_the_retention(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    storage: LocalFileStorage,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    conversation_id, answers = await _three_turns(app, client, engines)
    # 첫 답과 둘째 답에 자동 점수가 붙고, 둘째 답의 후보는 사용자가 검토 화면에서 확정합니다.
    await _auto_score(db_engine, answers[0]["id"])
    await _auto_score(db_engine, answers[1]["id"])
    listing = (await client.get("/training-samples", params={"status": ["candidate"]})).json()
    confirmed_id = next(
        item["id"] for item in listing["items"] if item["message_id"] == answers[1]["id"]
    )
    decided = await client.patch(f"/training-samples/{confirmed_id}", json={"status": "confirmed"})
    assert decided.status_code == 200, decided.text

    await _later_service(db_engine, storage, days=15).sweep()

    traces = await _traces(db_engine, conversation_id)
    # 자동 점수만 있는 턴의 것은 기한대로 치우고, 확정한 표본의 턴의 것은 남깁니다.
    assert [trace.input_key is not None for trace in traces] == [False, True, False]
    assert len(_input_files(tmp_path)) == 1
