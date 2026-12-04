"""
@file test_export_preview.py
@description 내보내기 전의 미리 보기와 가릴 문구 API를 실제 PostgreSQL로 확인합니다(TR-12).
@module backend.tests.test_export_preview
"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.messages import Message, Source, assistant_message, user_message
from shared.db.engine import create_session_factory, session_scope
from shared.db.tables.feedback import TrainingSampleRow
from shared.db.tables.settings import SettingRow
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PHONE = "010-1234-5678"
_ZERO_COUNTS = {"phrase": 0, "secret": 0, "email": 0, "phone": 0, "account": 0, "address": 0}


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(TrainingSampleRow))
        await session.execute(delete(SettingRow).where(SettingRow.key.like("feedback.%")))


@pytest.fixture(autouse=True)
async def clean_samples(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """미리 보기는 모든 대화의 표본을 검사하므로, 테스트마다 앞뒤로 비웁니다."""
    await _clear(db_engine)
    yield
    await _clear(db_engine)


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


def _turn(question: str, answer: str) -> list[Message]:
    return [user_message(question, source=Source.SCREEN), assistant_message(answer)]


async def _conversation(db_engine: AsyncEngine, *turns: list[Message]) -> tuple[str, list[str]]:
    """대화를 만들고 턴을 차례로 넣어, 대화 번호와 턴마다의 답의 번호를 내줍니다."""
    answer_ids: list[str] = []
    async with session_scope(create_session_factory(db_engine)) as session:
        repository = ConversationRepository(session)
        conversation = await repository.create()
        for turn_index, messages in enumerate(turns):
            stored = await repository.append_turn(
                conversation.id, messages, turn_index=turn_index, title=None
            )
            answer_ids.append(str(stored[-1].id))
        return str(conversation.id), answer_ids


async def _rate(client: httpx.AsyncClient, message_id: str, **body: Any) -> None:
    response = await client.post(f"/messages/{message_id}/feedback", json=body)
    assert response.status_code == 201, response.text


async def _preview(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.get("/dataset-exports/preview")
    assert response.status_code == 200, response.text
    preview: dict[str, Any] = response.json()
    return preview


def _texts(segments: list[dict[str, Any]]) -> str:
    return "".join(segment["text"] for segment in segments)


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        response = await bare.get("/dataset-exports/preview")
    assert response.status_code == 401


async def test_an_empty_preview_has_zero_counts(client: httpx.AsyncClient) -> None:
    preview = await _preview(client)

    assert (preview["sample_count"], preview["scanned_count"], preview["flagged_count"]) == (
        0,
        0,
        0,
    )
    assert (preview["mask_total"], preview["mask_counts"], preview["items"]) == (
        0,
        _ZERO_COUNTS,
        [],
    )


async def test_the_preview_shows_masks_without_the_original_text(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(
        db_engine,
        _turn(f"연락처는 {_PHONE} 이야", f"{_PHONE} 으로 저장했습니다."),
        _turn("오늘 일정 알려 줘", "오늘은 일정이 없습니다."),
    )
    await _rate(client, answers[0], rating="good")
    await _rate(client, answers[1], rating="good")

    preview = await _preview(client)

    assert (preview["sample_count"], preview["scanned_count"], preview["flagged_count"]) == (
        2,
        2,
        1,
    )
    assert preview["mask_total"] == 2
    assert preview["mask_counts"] == {**_ZERO_COUNTS, "phone": 2}
    assert len(preview["items"]) == 1
    item = preview["items"][0]
    assert item["mask_count"] == 2
    assert _texts(item["question"]) == "연락처는 [전화번호 가림] 이야"
    assert _texts(item["answer"]) == "[전화번호 가림] 으로 저장했습니다."
    assert [segment["mask"] for segment in item["question"]] == [None, "phone", None]
    assert _PHONE not in str(preview)


async def test_the_corrected_answer_is_what_gets_scanned(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _turn("메일 주소 알려 줘", "모릅니다."))
    await _rate(client, answers[0], corrected_text="someone@example.com 입니다.")

    preview = await _preview(client)

    assert preview["mask_counts"]["email"] == 1
    assert _texts(preview["items"][0]["answer"]) == "[이메일 가림] 입니다."


async def test_only_confirmed_samples_are_previewed(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(
        db_engine,
        _turn(f"번호는 {_PHONE}", "알겠습니다."),
        _turn("메일은 a@example.com", "저장했습니다."),
    )
    # 하나는 나쁨이라 후보로 남고, 하나는 확정했다가 뺍니다.
    await _rate(client, answers[0], rating="bad")
    await _rate(client, answers[1], rating="good")
    listing = await client.get("/training-samples", params={"status": "confirmed"})
    sample_id = listing.json()["items"][0]["id"]
    assert (await _preview(client))["flagged_count"] == 1

    await client.patch(f"/training-samples/{sample_id}", json={"status": "excluded"})

    preview = await _preview(client)
    assert (preview["sample_count"], preview["mask_total"], preview["items"]) == (0, 0, [])


async def test_registered_phrases_are_masked_in_the_preview(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(
        db_engine, _turn("오로라 프로젝트 일정 알려 줘", "오로라 프로젝트는 다음 주에 시작합니다.")
    )
    await _rate(client, answers[0], rating="good")
    assert (await _preview(client))["mask_total"] == 0

    saved = await client.put("/dataset-exports/masked-phrases", json={"phrases": [" 오로라 "]})

    assert saved.status_code == 200
    assert saved.json() == {"phrases": ["오로라"]}
    assert (await client.get("/dataset-exports/masked-phrases")).json() == {"phrases": ["오로라"]}
    preview = await _preview(client)
    assert preview["mask_counts"]["phrase"] == 2
    assert _texts(preview["items"][0]["question"]) == "[등록한 문구 가림] 프로젝트 일정 알려 줘"


@pytest.mark.parametrize(
    "phrases",
    [["가"], ["같은 문구", "같은 문구"], ["가" * 201], [f"문구 {index}" for index in range(101)]],
)
async def test_phrases_out_of_bounds_are_refused(
    client: httpx.AsyncClient, phrases: list[str]
) -> None:
    response = await client.put("/dataset-exports/masked-phrases", json={"phrases": phrases})

    assert response.status_code == 422
    assert (await client.get("/dataset-exports/masked-phrases")).json() == {"phrases": []}


async def test_an_unrecorded_conversation_is_left_out_of_the_preview(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(
        db_engine, _turn(f"번호는 {_PHONE}", "알겠습니다.")
    )
    await _rate(client, answers[0], rating="good")

    await client.patch(f"/conversations/{conversation_id}", json={"recorded": False})

    preview = await _preview(client)
    assert (preview["sample_count"], preview["mask_total"]) == (0, 0)
