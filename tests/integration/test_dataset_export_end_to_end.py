"""
@file test_dataset_export_end_to_end.py
@description 답을 평가해 확정한 표본이 묶음의 파일이 되기까지를, 백엔드 API와 작업 실행기의 처리기를 실제 PostgreSQL로 이어 확인합니다.
@module tests.integration.test_dataset_export_end_to_end

백엔드의 피드백 API와 묶음 API(IF-02) → 작업 테이블(IF-04) → 작업 실행기의 묶음 만들기 처리기 → Data Storage.
입력의 전문이 든 턴은 처리기의 테스트(scheduler.tests.test_dataset_export_handler)가 따로 봅니다.
"""

import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.messages import Source, assistant_message, user_message
from scheduler.jobs.dataset_export.handler import DatasetExportHandler
from scheduler.jobs.runner import JobRunner
from shared.config.settings import JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.tables.feedback import DatasetExportRow, TrainingSampleRow
from shared.db.tables.jobs import JobRow
from shared.db.tables.settings import SettingRow
from shared.domain.datasets import (
    CONVERSATIONS_FILE,
    MANIFEST_FILE,
    SFT_PAIRS_FILE,
    TRACE_STORE_FILE,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.keys import dataset_export_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


async def _clear(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
        await session.execute(delete(DatasetExportRow))
        await session.execute(delete(TrainingSampleRow))
        await session.execute(delete(SettingRow).where(SettingRow.key.like("feedback.%")))


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    await _clear(factory)
    yield factory
    await _clear(factory)


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path)


@pytest.fixture
def app(db_engine: AsyncEngine, storage: LocalFileStorage) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, storage=storage)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _answer(session_factory: SessionFactory, question: str, answer: str) -> str:
    """질문과 답 한 턴짜리 대화를 만들어 답의 번호를 내줍니다."""
    async with session_scope(session_factory) as session:
        repository = ConversationRepository(session)
        conversation = await repository.create()
        stored = await repository.append_turn(
            conversation.id,
            [user_message(question, source=Source.SCREEN), assistant_message(answer)],
            turn_index=0,
            title=None,
        )
        return str(stored[-1].id)


async def _lines(storage: LocalFileStorage, version: int, name: str) -> list[dict[str, Any]]:
    text = (await storage.read_bytes(dataset_export_key(version, name))).decode("utf-8")
    return [json.loads(line) for line in text.splitlines()]


async def test_rated_answers_become_a_bundle_and_deleting_removes_it(
    client: httpx.AsyncClient, session_factory: SessionFactory, storage: LocalFileStorage
) -> None:
    # 1) 답 셋: 좋음, 고친 답, 나쁨. 가릴 문구도 하나 등록합니다.
    good = await _answer(session_factory, "내 번호는 010-1234-5678이야", "기억해 두겠습니다.")
    fixed = await _answer(session_factory, "달빛 계획의 수도는 어디야", "부산입니다.")
    bad = await _answer(session_factory, "아무 말", "엉뚱한 답")
    for message_id, body in (
        (good, {"rating": "good"}),
        (fixed, {"corrected_text": "서울입니다."}),
        (bad, {"rating": "bad"}),
    ):
        response = await client.post(f"/messages/{message_id}/feedback", json=body)
        assert response.status_code == 201, response.text
    response = await client.put("/dataset-exports/masked-phrases", json={"phrases": ["달빛 계획"]})
    assert response.status_code == 200, response.text

    # 2) 묶음 만들기를 요청하고, 작업 실행기가 작업 하나를 처리합니다.
    response = await client.post("/dataset-exports")
    assert response.status_code == 202, response.text
    created = response.json()
    runner = JobRunner(
        session_factory=session_factory,
        handlers=[DatasetExportHandler(session_factory=session_factory, storage=storage)],
        settings=JobQueueSettings(poll_seconds=0.01, heartbeat_seconds=30, _env_file=None),
    )
    assert await runner.run_once() is True

    # 3) 목록: 확정한 둘만 들어가고, 가린 곳은 미리 보기와 같은 수입니다.
    listing = (await client.get("/dataset-exports")).json()
    item = listing["items"][0]
    assert (item["id"], item["status"], item["sample_count"]) == (created["id"], "ready", 2)
    preview = (await client.get("/dataset-exports/preview")).json()
    assert item["mask_count"] == preview["mask_total"] == 2
    assert [file["name"] for file in item["files"]] == [
        TRACE_STORE_FILE,
        SFT_PAIRS_FILE,
        CONVERSATIONS_FILE,
        MANIFEST_FILE,
    ]
    version = created["version"]
    manifest_path = storage.local_path(dataset_export_key(version, MANIFEST_FILE))
    assert item["folder"] == str(manifest_path.parent)

    # 4) 파일: 원문은 없고, 고친 답이 답이며, 나쁨은 빠집니다.
    pairs = await _lines(storage, version, SFT_PAIRS_FILE)
    assert [(pair["input"], pair["output"]) for pair in pairs] == [
        ("내 번호는 [전화번호 가림]이야", "기억해 두겠습니다."),
        ("[등록한 문구 가림]의 수도는 어디야", "서울입니다."),
    ]
    conversations = await _lines(storage, version, CONVERSATIONS_FILE)
    assert [line["messages"][-1]["content"] for line in conversations] == [
        "기억해 두겠습니다.",
        "서울입니다.",
    ]
    path = storage.local_path(dataset_export_key(version, TRACE_STORE_FILE))
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT query, result, outcome, feedback FROM traces ORDER BY id"
        ).fetchall()
    assert rows == [
        ("내 번호는 [전화번호 가림]이야", "기억해 두겠습니다.", "success", 1.0),
        ("[등록한 문구 가림]의 수도는 어디야", "서울입니다.", "success", 1.0),
    ]
    manifest = json.loads(await storage.read_bytes(dataset_export_key(version, MANIFEST_FILE)))
    assert manifest["checksum"] == item["checksum"]
    assert manifest["criteria"]["masked_phrase_count"] == 1

    # 5) 지우면 파일과 목록의 줄이 함께 사라집니다.
    assert (await client.delete(f"/dataset-exports/{created['id']}")).status_code == 204
    assert (await client.get("/dataset-exports")).json()["items"] == []
    assert await storage.stat(dataset_export_key(version, TRACE_STORE_FILE)) is None
    assert await storage.stat(dataset_export_key(version, MANIFEST_FILE)) is None
