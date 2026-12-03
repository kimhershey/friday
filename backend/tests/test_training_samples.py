"""
@file test_training_samples.py
@description 학습 표본 API(SVC-FB)를 실제 PostgreSQL로 확인합니다(TR-11, TR-13).
@module backend.tests.test_training_samples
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
from harness.messages import (
    Message,
    Source,
    ToolCall,
    Trust,
    assistant_message,
    tool_message,
    user_message,
)
from shared.db.engine import create_session_factory, session_scope
from shared.db.tables.feedback import TrainingSampleRow
from shared.db.tables.settings import SettingRow
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_MISSING_ID = "00000000-0000-4000-8000-000000000000"


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(TrainingSampleRow))
        await session.execute(delete(SettingRow).where(SettingRow.key.like("feedback.%")))


@pytest.fixture(autouse=True)
async def clean_samples(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """표본의 수는 모든 대화의 것을 세므로, 테스트마다 앞뒤로 비웁니다."""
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


def _plain_turn(question: str, answer: str) -> list[Message]:
    return [user_message(question, source=Source.SCREEN), assistant_message(answer)]


def _web_turn(question: str, answer: str) -> list[Message]:
    """웹 페이지를 읽고 답한 턴."""
    call = ToolCall(id="call-1", name="read_web_page", arguments={"url": "https://example.com"})
    return [
        user_message(question, source=Source.SCREEN),
        assistant_message("", tool_calls=(call,)),
        tool_message("call-1", "페이지의 글", source=Source.EXTERNAL, trust=Trust.UNTRUSTED),
        assistant_message(answer),
    ]


async def _conversation(db_engine: AsyncEngine, *turns: list[Message]) -> tuple[str, list[str]]:
    """
    대화를 만들고 턴을 차례로 넣습니다.

    @returns: 대화 번호와, 턴마다 마지막 답의 메시지 번호
    """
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


async def _leave(client: httpx.AsyncClient, message_id: str, **body: Any) -> None:
    response = await client.post(f"/messages/{message_id}/feedback", json=body)
    assert response.status_code == 201, response.text


async def _listing(client: httpx.AsyncClient, *statuses: str) -> dict[str, Any]:
    response = await client.get("/training-samples", params={"status": list(statuses)})
    assert response.status_code == 200, response.text
    listing: dict[str, Any] = response.json()
    return listing


async def _only(client: httpx.AsyncClient, status: str) -> dict[str, Any]:
    """그 상태의 표본이 하나뿐일 때 그것을 내줍니다."""
    items: list[dict[str, Any]] = (await _listing(client, status))["items"]
    assert len(items) == 1, items
    return items[0]


async def _decide(client: httpx.AsyncClient, sample_id: str, **body: Any) -> httpx.Response:
    return await client.patch(f"/training-samples/{sample_id}", json=body)


# ── 표본이 생기는 규칙 ───────────────────────────────────────


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        response = await bare.get("/training-samples")
    assert response.status_code == 401


async def test_a_good_rating_makes_a_confirmed_sample(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("서울 날씨", "맑습니다"))

    await _leave(client, answers[0], rating="good")

    listing = await _listing(client, "confirmed")
    sample = listing["items"][0]
    assert listing["counts"] == {"candidate": 0, "confirmed": 1, "excluded": 0, "eval": 0}
    assert (sample["question"], sample["answer"]) == ("서울 날씨", "맑습니다")
    assert (sample["message_id"], sample["conversation_id"]) == (answers[0], conversation_id)
    assert (sample["score"], sample["decided_by"], sample["can_confirm"]) == (1.0, "auto", True)
    assert (sample["kind"], sample["origin"], sample["corrected_text"]) == (
        "rating",
        "user_rating",
        None,
    )


async def test_a_bad_rating_waits_as_a_candidate_until_it_is_corrected(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("수도는", "부산입니다"))
    await _leave(client, answers[0], rating="bad", reason_tags=["wrong_fact"])
    candidate = await _only(client, "candidate")
    assert (candidate["score"], candidate["can_confirm"]) == (0.0, False)

    refused = await _decide(client, candidate["id"], status="confirmed")
    confirmed = await _decide(
        client, candidate["id"], status="confirmed", corrected_text=" 서울입니다 "
    )

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "sample_needs_correction"
    assert confirmed.status_code == 200, confirmed.text
    view = confirmed.json()
    assert (view["status"], view["decided_by"], view["score"]) == ("confirmed", "user", 1.0)
    assert (view["answer"], view["corrected_text"]) == ("부산입니다", "서울입니다")
    assert (view["kind"], view["reason_tags"]) == ("correction", ["wrong_fact"])


async def test_a_corrected_answer_left_in_the_chat_is_confirmed(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("수도는", "부산입니다"))

    await _leave(client, answers[0], corrected_text="서울입니다")

    sample = await _only(client, "confirmed")
    assert (sample["score"], sample["corrected_text"]) == (1.0, "서울입니다")


@pytest.mark.parametrize(("score", "status"), [(0.7, "confirmed"), (0.6, "candidate")])
async def test_a_direct_score_is_confirmed_from_the_threshold(
    client: httpx.AsyncClient, db_engine: AsyncEngine, score: float, status: str
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", f"답 {score}"))

    await _leave(client, answers[0], score=score)

    assert (await _only(client, status))["score"] == score


async def test_a_turn_that_read_outside_text_needs_the_user_to_confirm(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _web_turn("기사 요약", "요약입니다"))
    await _leave(client, answers[0], rating="good")
    candidate = await _only(client, "candidate")
    assert (candidate["needs_review"], candidate["can_confirm"]) == (True, True)

    response = await _decide(client, candidate["id"], status="confirmed")

    assert response.status_code == 200
    assert (await _only(client, "confirmed"))["decided_by"] == "user"


async def test_the_same_pair_is_kept_only_once(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(
        db_engine, _plain_turn("안녕", "안녕하세요"), _plain_turn("안녕", "안녕하세요")
    )

    await _leave(client, answers[0], rating="good")
    await _leave(client, answers[1], rating="good")

    kept = await _only(client, "confirmed")
    left_out = await _only(client, "excluded")
    assert kept["message_id"] == answers[0]
    assert (left_out["message_id"], left_out["exclusion_reason"]) == (answers[1], "duplicate")


async def test_withdrawing_the_feedback_removes_the_sample(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")

    response = await client.delete(f"/messages/{answers[0]}/feedback")

    assert response.status_code == 204
    listing = await _listing(client, "candidate", "confirmed", "excluded", "eval")
    assert listing["items"] == []
    assert listing["counts"] == {"candidate": 0, "confirmed": 0, "excluded": 0, "eval": 0}


# ── 검토 화면의 결정 ─────────────────────────────────────────


async def test_an_excluded_sample_stays_out_and_can_come_back(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")
    sample = await _only(client, "confirmed")

    excluded = await _decide(client, sample["id"], status="excluded")
    # 평가를 다시 남겨도 사용자가 뺀 것은 그대로 둡니다.
    await _leave(client, answers[0], score=0.9)
    still_out = await _only(client, "excluded")
    back = await _decide(client, sample["id"], status="candidate")

    assert (excluded.json()["status"], excluded.json()["exclusion_reason"]) == ("excluded", "user")
    assert (still_out["score"], still_out["decided_by"]) == (0.9, "user")
    assert (back.json()["status"], back.json()["exclusion_reason"]) == ("candidate", None)


async def test_a_confirmed_sample_falls_back_when_its_rating_turns_bad(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _web_turn("기사 요약", "요약입니다"))
    await _leave(client, answers[0], rating="good")
    sample = await _only(client, "candidate")
    await _decide(client, sample["id"], status="confirmed")

    await _leave(client, answers[0], rating="bad")

    fallen = await _only(client, "candidate")
    assert (fallen["id"], fallen["decided_by"], fallen["score"]) == (sample["id"], "auto", 0.0)


async def test_a_sample_sent_to_the_eval_set_leaves_the_training_set(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(
        db_engine, _plain_turn("하나", "첫 답"), _plain_turn("둘", "둘째 답")
    )
    await _leave(client, answers[0], rating="good")
    await _leave(client, answers[1], rating="bad")
    good = await _only(client, "confirmed")
    bad = await _only(client, "candidate")

    sent = await _decide(client, good["id"], status="eval")
    refused = await _decide(client, bad["id"], status="eval")

    assert sent.json()["status"] == "eval"
    assert refused.status_code == 409
    listing = await _listing(client, "excluded", "eval")
    assert [item["id"] for item in listing["items"]] == [good["id"]]
    assert listing["counts"] == {"candidate": 1, "confirmed": 0, "excluded": 0, "eval": 1}


async def test_a_correction_is_only_taken_with_a_keeping_decision(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="bad")
    sample = await _only(client, "candidate")

    response = await _decide(client, sample["id"], status="excluded", corrected_text="고친 답")

    assert response.status_code == 422
    assert (await _only(client, "candidate"))["corrected_text"] is None


async def test_reviewing_works_while_collection_is_off(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "틀린 답"))
    await _leave(client, answers[0], rating="bad")
    sample = await _only(client, "candidate")
    await client.put("/feedback/settings", json={"collection": False})

    response = await _decide(client, sample["id"], status="confirmed", corrected_text="맞는 답")

    assert response.status_code == 200, response.text
    assert response.json()["corrected_text"] == "맞는 답"


async def test_an_unknown_sample_is_not_found(client: httpx.AsyncClient) -> None:
    plain = await _decide(client, _MISSING_ID, status="excluded")
    corrected = await _decide(client, _MISSING_ID, status="confirmed", corrected_text="답")

    assert plain.status_code == 404
    assert plain.json()["error"]["code"] == "training_sample_not_found"
    assert corrected.status_code == 404


async def test_without_a_status_only_the_counts_are_given(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")

    listing = await _listing(client)

    assert listing["items"] == []
    assert listing["counts"]["confirmed"] == 1


# ── 기록하지 않는 대화와 지운 대화(TR-13) ─────────────────────


async def test_an_unrecorded_conversation_is_left_out_of_lists_and_counts(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")
    sample = await _only(client, "confirmed")

    await client.patch(f"/conversations/{conversation_id}", json={"recorded": False})
    hidden = await _listing(client, "confirmed")
    refused = await _decide(client, sample["id"], status="excluded")
    await client.patch(f"/conversations/{conversation_id}", json={"recorded": True})

    assert (hidden["items"], hidden["counts"]["confirmed"]) == ([], 0)
    assert refused.status_code == 404
    assert (await _only(client, "confirmed"))["id"] == sample["id"]


async def test_deleting_a_conversation_deletes_its_samples(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")

    response = await client.delete(f"/conversations/{conversation_id}")

    assert response.status_code == 204
    assert (await _listing(client, "confirmed"))["counts"]["confirmed"] == 0
