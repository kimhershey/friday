"""
@file test_collected_records.py
@description 모은 기록 지우기 API를 실제 PostgreSQL, 대본 엔진, 임시 Data Storage로 확인합니다(TR-13).
@module backend.tests.test_collected_records

지우는 것은 학습 표본, 평가와 고친 답, 입력의 전문입니다. 대화와 수치만 담은 실행 기록은 남습니다.
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.engines.scripted import text_script
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository
from shared.db.tables.conversations import TurnTraceRow
from shared.db.tables.feedback import DatasetExportRow, FeedbackEventRow, TrainingSampleRow
from shared.db.tables.jobs import JobRow
from shared.db.tables.settings import SettingRow
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


async def _clear(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
        await session.execute(delete(DatasetExportRow))
        await session.execute(delete(TrainingSampleRow))
        await session.execute(delete(FeedbackEventRow))
        await session.execute(delete(SettingRow).where(SettingRow.key.like("feedback.%")))
        # 앞선 테스트가 남긴 입력의 전문도 모은 기록으로 세므로, 저장 키를 비워 둡니다.
        await session.execute(update(TurnTraceRow).values(input_key=None))


@pytest.fixture
def session_factory(db_engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
async def clean_records(session_factory: SessionFactory) -> AsyncIterator[None]:
    """모은 기록은 모든 대화의 것을 함께 지우므로, 테스트마다 앞뒤로 비웁니다."""
    await _clear(session_factory)
    yield
    await _clear(session_factory)


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def app(db_engine: AsyncEngine, engines: ScriptedEngines, tmp_path: Path) -> FastAPI:
    return create_app(
        build_test_settings(),
        engine=db_engine,
        chat_engines=engines,
        storage=LocalFileStorage(tmp_path),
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


async def _rated_turn(
    client: httpx.AsyncClient, app: FastAPI, engines: ScriptedEngines, text: str, rating: str
) -> str:
    """새 대화에서 한 턴을 돌리고 그 답을 평가합니다. 대화 번호를 돌려줍니다."""
    created = await client.post("/conversations")
    conversation_id = str(created.json()["id"])
    engines.scripts.append(text_script(f"{text}에 대한 답입니다."))
    turn = await client.post(f"/conversations/{conversation_id}/turns", json={"text": text})
    assert turn.status_code == 200, turn.text
    await app.state.conversation_service.drain()

    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()["items"]
    answer_id = [item["id"] for item in messages if item["role"] == "assistant"][-1]
    rated = await client.post(f"/messages/{answer_id}/feedback", json={"rating": rating})
    assert rated.status_code == 201, rated.text
    return conversation_id


async def _count(session_factory: SessionFactory, table: type) -> int:
    async with session_scope(session_factory) as session:
        count: int = (await session.execute(select(func.count()).select_from(table))).scalar_one()
        return count


def _input_files(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "traces").rglob("*.json.gz"))


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        response = await bare.delete("/feedback/collected")
    assert response.status_code == 401


async def test_clearing_removes_samples_feedback_and_inputs_but_keeps_conversations(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    session_factory: SessionFactory,
    tmp_path: Path,
) -> None:
    await assign_model(db_engine)
    first = await _rated_turn(client, app, engines, "첫 질문", "good")
    second = await _rated_turn(client, app, engines, "둘째 질문", "bad")
    counts = (await client.get("/training-samples")).json()["counts"]
    assert sum(counts.values()) == 2
    assert len(_input_files(tmp_path)) == 2

    response = await client.delete("/feedback/collected")

    assert response.status_code == 200, response.text
    assert response.json() == {"samples": 2, "feedback": 2, "inputs": 2}
    # 후보, 확정, 제외가 모두 비고, 평가와 입력의 전문도 사라집니다.
    assert sum((await client.get("/training-samples")).json()["counts"].values()) == 0
    assert await _count(session_factory, FeedbackEventRow) == 0
    assert _input_files(tmp_path) == []
    for conversation_id in (first, second):
        assert (await client.get(f"/conversations/{conversation_id}/feedback")).json()[
            "items"
        ] == []
        # 대화의 글은 그대로입니다.
        messages = await client.get(f"/conversations/{conversation_id}/messages")
        assert len(messages.json()["items"]) == 2

    # 수치만 담은 실행 기록은 남고, 입력의 전문을 가리키던 키만 빕니다.
    async with session_scope(session_factory) as session:
        statement = select(TurnTraceRow.input_key).where(
            TurnTraceRow.conversation_id.in_([uuid.UUID(first), uuid.UUID(second)])
        )
        assert list((await session.execute(statement)).scalars().all()) == [None, None]


async def test_clearing_with_nothing_collected_reports_zero(client: httpx.AsyncClient) -> None:
    response = await client.delete("/feedback/collected")

    assert response.status_code == 200
    assert response.json()["samples"] == 0
    assert response.json()["feedback"] == 0


async def test_nothing_is_cleared_while_a_bundle_is_being_built(
    app: FastAPI,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    session_factory: SessionFactory,
) -> None:
    await assign_model(db_engine)
    await _rated_turn(client, app, engines, "질문", "good")
    async with session_scope(session_factory) as session:
        await DatasetExportRepository(session).create()

    response = await client.delete("/feedback/collected")

    assert (response.status_code, response.json()["error"]["code"]) == (409, "export_in_progress")
    assert await _count(session_factory, TrainingSampleRow) == 1
    assert await _count(session_factory, FeedbackEventRow) == 1
