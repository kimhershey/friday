"""
@file test_feedback.py
@description 피드백 API(SVC-FB)와 방금 답을 평가하는 도구를 실제 PostgreSQL로 확인합니다(TR-08, TR-09, TR-13).
@module backend.tests.test_feedback
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.core.errors import ApiError
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.schemas.feedback import CorrectedToolCall, FeedbackBody
from backend.app.services.feedback_service import FeedbackService
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.feedback_tools import RateLastAnswerTool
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
from shared.config.settings import FeedbackSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.tables.feedback import FeedbackEventRow
from shared.db.tables.settings import SettingRow
from shared.domain.feedback import ReasonTag
from shared.domain.tools import PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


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
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


@pytest.fixture
def service(db_engine: AsyncEngine) -> FeedbackService:
    return FeedbackService(
        session_factory=create_session_factory(db_engine), collection_default=True
    )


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


async def _leave(client: httpx.AsyncClient, message_id: str, **body: Any) -> dict[str, Any]:
    response = await client.post(f"/messages/{message_id}/feedback", json=body)
    assert response.status_code == 201, response.text
    view: dict[str, Any] = response.json()
    return view


async def _items(client: httpx.AsyncClient, conversation_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/conversations/{conversation_id}/feedback")
    assert response.status_code == 200
    items: list[dict[str, Any]] = response.json()["items"]
    return items


async def _row_count(db_engine: AsyncEngine, conversation_id: str) -> int:
    async with session_scope(create_session_factory(db_engine)) as session:
        statement = select(func.count()).where(
            FeedbackEventRow.conversation_id == uuid.UUID(conversation_id)
        )
        count: int = (await session.execute(statement)).scalar_one()
        return count


# ── 평가 남기기 ─────────────────────────────────────────────


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        response = await bare.get("/feedback/settings")
    assert response.status_code == 401


async def test_good_and_bad_ratings_are_scored_one_and_zero(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(
        db_engine, _plain_turn("하나", "첫 답"), _plain_turn("둘", "둘째 답")
    )

    good = await _leave(client, answers[0], rating="good")
    bad = await _leave(client, answers[1], rating="bad", reason_tags=["wrong_fact", "too_long"])

    assert (good["score"], good["origin"], good["kind"]) == (1.0, "user_rating", "rating")
    assert (bad["score"], bad["turn_index"]) == (0.0, 1)
    assert bad["reason_tags"] == ["wrong_fact", "too_long"]
    assert [item["message_id"] for item in await _items(client, conversation_id)] == answers


async def test_a_direct_score_is_kept_as_given(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))

    view = await _leave(client, answers[0], score=0.8)

    assert (view["score"], view["origin"]) == (0.8, "user_score")


async def test_a_corrected_answer_marks_the_original_as_bad(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("수도는?", "부산입니다"))

    view = await _leave(
        client, answers[0], corrected_text="  서울입니다  ", reason_tags=["wrong_fact"]
    )

    assert (view["kind"], view["score"], view["corrected_text"]) == (
        "correction",
        0.0,
        "서울입니다",
    )
    assert (await _items(client, conversation_id))[0]["corrected_text"] == "서울입니다"


async def test_a_correct_tool_call_is_kept_with_the_corrected_answer(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(
        db_engine, _plain_turn("내일 서울 날씨는?", "모르겠습니다")
    )
    tool_call = {"name": "web_search", "arguments": {"query": "내일 서울 날씨"}}

    view = await _leave(
        client,
        answers[0],
        corrected_text="검색해 보니 맑습니다",
        reason_tags=["wrong_tool"],
        corrected_tool_call=tool_call,
    )

    assert view["corrected_tool_call"] == tool_call
    assert (await _items(client, conversation_id))[0]["corrected_tool_call"] == tool_call


async def test_no_tool_can_be_the_correct_tool_call(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _web_turn("안녕?", "페이지에 따르면 안녕하세요"))

    view = await _leave(
        client, answers[0], corrected_text="안녕하세요", corrected_tool_call={"name": "none"}
    )

    assert view["corrected_tool_call"] == {"name": "none", "arguments": {}}


async def test_a_plain_correction_has_no_tool_call(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("수도는?", "부산입니다"))

    view = await _leave(client, answers[0], corrected_text="서울입니다")

    assert view["corrected_tool_call"] is None


async def test_an_unregistered_tool_is_refused_as_the_correct_tool(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))

    response = await client.post(
        f"/messages/{answers[0]}/feedback",
        json={"corrected_text": "고친 답", "corrected_tool_call": {"name": "no_such_tool"}},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "feedback_tool_unknown"


async def test_a_tool_that_is_gone_can_be_left_again_with_other_reasons(
    db_engine: AsyncEngine,
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    known = {"mcp_notes_search"}
    service = FeedbackService(
        session_factory=create_session_factory(db_engine),
        collection_default=True,
        is_known_tool=lambda name: name in known,
    )
    message_id = uuid.UUID(answers[0])
    tool_call = CorrectedToolCall(name="mcp_notes_search", arguments={"query": "회의"})
    await service.leave(
        message_id,
        FeedbackBody(corrected_text="고친 답", corrected_tool_call=tool_call),
        channel=RequestChannel.SCREEN,
    )

    # 그 도구가 등록부에서 빠진 뒤에도, 같은 이름은 이유만 바꿔 다시 남길 수 있습니다.
    known.clear()
    again = await service.leave(
        message_id,
        FeedbackBody(
            corrected_text="고친 답",
            reason_tags=[ReasonTag.WRONG_TOOL],
            corrected_tool_call=tool_call,
        ),
        channel=RequestChannel.SCREEN,
    )
    other = FeedbackBody(
        corrected_text="고친 답", corrected_tool_call=CorrectedToolCall(name="mcp_other")
    )

    assert again.corrected_tool_call == tool_call
    with pytest.raises(ApiError) as refused:
        await service.leave(message_id, other, channel=RequestChannel.SCREEN)
    assert refused.value.code == "feedback_tool_unknown"


async def test_a_new_rating_replaces_the_old_one_but_history_is_kept(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))

    await _leave(client, answers[0], rating="good")
    await _leave(client, answers[0], rating="bad")

    items = await _items(client, conversation_id)
    assert [item["score"] for item in items] == [0.0]
    # 덧붙이기만 하므로 앞의 평가도 테이블에 남아 있습니다.
    assert await _row_count(db_engine, conversation_id) == 2


async def test_withdrawn_feedback_is_not_listed(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")

    first = await client.delete(f"/messages/{answers[0]}/feedback")
    again = await client.delete(f"/messages/{answers[0]}/feedback")

    assert (first.status_code, again.status_code) == (204, 204)
    assert await _items(client, conversation_id) == []
    # 두 번째 거두기는 줄을 더하지 않습니다.
    assert await _row_count(db_engine, conversation_id) == 2


async def test_feedback_can_be_left_again_after_withdrawing(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="bad")
    await client.delete(f"/messages/{answers[0]}/feedback")

    await _leave(client, answers[0], rating="good")

    assert [item["score"] for item in await _items(client, conversation_id)] == [1.0]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"rating": "good", "score": 0.5},
        {"rating": "great"},
        {"score": 1.2},
        {"corrected_text": "   "},
        {"rating": "bad", "reason_tags": ["wrong_fact", "wrong_fact"]},
        {"rating": "bad", "reason_tags": ["no_such_tag"]},
        # 올바른 도구 호출은 고친 답과 함께만 적습니다.
        {"rating": "bad", "corrected_tool_call": {"name": "web_search"}},
        {"corrected_text": "답", "corrected_tool_call": {"name": ""}},
        {"corrected_text": "답", "corrected_tool_call": {"name": "none", "arguments": {"a": 1}}},
        {"corrected_text": "답", "corrected_tool_call": {"name": "web_search", "arguments": []}},
        {
            "corrected_text": "답",
            "corrected_tool_call": {"name": "web_search", "arguments": {"query": "가" * 4000}},
        },
    ],
)
async def test_malformed_feedback_is_refused(
    client: httpx.AsyncClient, db_engine: AsyncEngine, body: dict[str, Any]
) -> None:
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))

    response = await client.post(f"/messages/{answers[0]}/feedback", json=body)

    assert response.status_code == 422


async def test_only_answers_can_be_rated(client: httpx.AsyncClient, db_engine: AsyncEngine) -> None:
    conversation_id, _ = await _conversation(db_engine, _web_turn("질문", "답"))
    async with session_scope(create_session_factory(db_engine)) as session:
        stored = await ConversationRepository(session).list_messages(uuid.UUID(conversation_id))
    # 사용자의 말, 도구만 부른 메시지, 도구의 결과는 평가할 수 없습니다.
    not_answers = [str(item.id) for item in stored[:3]]

    codes = []
    for message_id in [*not_answers, str(uuid.uuid4())]:
        response = await client.post(f"/messages/{message_id}/feedback", json={"rating": "good"})
        codes.append((response.status_code, response.json()["error"]["code"]))

    assert codes == [(404, "feedback_answer_not_found")] * 4


async def test_feedback_on_a_turn_that_read_outside_text_needs_review(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    _, answers = await _conversation(
        db_engine, _plain_turn("하나", "첫 답"), _web_turn("둘", "웹에서 읽은 답")
    )

    plain = await _leave(client, answers[0], rating="good")
    external = await _leave(client, answers[1], rating="good")

    assert (plain["needs_review"], external["needs_review"]) == (False, True)


async def test_feedback_of_an_unknown_conversation_is_not_found(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(f"/conversations/{uuid.uuid4()}/feedback")

    assert (response.status_code, response.json()["error"]["code"]) == (
        404,
        "conversation_not_found",
    )


# ── 수집 켜고 끄기, 대화 지우기 (TR-13) ─────────────────────────────


async def test_collection_can_be_turned_off_and_then_feedback_is_refused(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")
    assert (await client.get("/feedback/settings")).json()["collection"] is True

    turned_off = await client.put("/feedback/settings", json={"collection": False})
    refused = await client.post(f"/messages/{answers[0]}/feedback", json={"rating": "bad"})
    listed = await client.get(f"/conversations/{conversation_id}/feedback")

    assert turned_off.json()["collection"] is False
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "feedback_collection_off",
    )
    # 이미 남긴 것은 그대로 보이고, 화면은 수집이 꺼졌다는 것을 압니다.
    assert (listed.json()["collection"], listed.json()["recorded"]) == (False, True)
    assert [item["score"] for item in listed.json()["items"]] == [1.0]


async def test_sensitive_tool_results_are_left_out_until_the_user_says_otherwise(
    client: httpx.AsyncClient,
) -> None:
    # 정한 적이 없으면 뺍니다(TR-13).
    before = await client.get("/feedback/settings")

    turned_off = await client.put("/feedback/settings", json={"exclude_sensitive_tools": False})
    # 한 값만 바꿔도 다른 값은 그대로입니다.
    collection_off = await client.put("/feedback/settings", json={"collection": False})

    assert before.json() == {
        "collection": True,
        "exclude_sensitive_tools": True,
        "auto_judge": False,
    }
    assert turned_off.json() == {
        "collection": True,
        "exclude_sensitive_tools": False,
        "auto_judge": False,
    }
    assert collection_off.json() == {
        "collection": False,
        "exclude_sensitive_tools": False,
        "auto_judge": False,
    }


async def test_the_judge_model_is_off_until_the_user_turns_it_on(
    client: httpx.AsyncClient,
) -> None:
    # 채점 모델은 기본으로 꺼 둡니다(TR-10).
    before = await client.get("/feedback/settings")

    turned_on = await client.put("/feedback/settings", json={"auto_judge": True})

    assert before.json()["auto_judge"] is False
    assert turned_on.json() == {
        "collection": True,
        "exclude_sensitive_tools": True,
        "auto_judge": True,
    }


async def test_feedback_can_still_be_withdrawn_while_collection_is_off(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")
    await client.put("/feedback/settings", json={"collection": False})

    response = await client.delete(f"/messages/{answers[0]}/feedback")

    assert response.status_code == 204
    assert await _items(client, conversation_id) == []


async def test_collection_starts_off_when_the_environment_says_so(
    db_engine: AsyncEngine,
) -> None:
    settings = build_test_settings(
        feedback=FeedbackSettings(collection_default=False, _env_file=None)
    )
    app = create_app(settings, engine=db_engine)
    _, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as client:
        before = await client.get("/feedback/settings")
        refused = await client.post(f"/messages/{answers[0]}/feedback", json={"rating": "good"})
        # 사용자가 켜면 환경변수의 초기값보다 그 값이 우선합니다.
        await client.put("/feedback/settings", json={"collection": True})
        accepted = await client.post(f"/messages/{answers[0]}/feedback", json={"rating": "good"})

    assert before.json()["collection"] is False
    assert (refused.status_code, accepted.status_code) == (409, 201)


async def test_deleting_a_conversation_deletes_its_feedback(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    conversation_id, answers = await _conversation(db_engine, _plain_turn("질문", "답"))
    await _leave(client, answers[0], rating="good")

    deleted = await client.delete(f"/conversations/{conversation_id}")

    assert deleted.status_code == 204
    assert await _row_count(db_engine, conversation_id) == 0


# ── 방금 답을 평가하는 도구 ────────────────────────────────────────


def _context(conversation_id: str | None) -> ToolContext:
    return ToolContext(
        turn_id="t1",
        conversation_id=uuid.UUID(conversation_id) if conversation_id is not None else None,
        channel=RequestChannel.VOICE,
        now=_NOW,
    )


async def test_the_tool_rates_the_latest_answer_of_the_conversation(
    client: httpx.AsyncClient, db_engine: AsyncEngine, service: FeedbackService
) -> None:
    conversation_id, answers = await _conversation(
        db_engine, _plain_turn("하나", "첫 답"), _plain_turn("둘", "둘째 답")
    )
    tool = RateLastAnswerTool(feedback=service)

    output = await tool.run({"rating": "good"}, _context(conversation_id))

    items = await _items(client, conversation_id)
    assert (output.is_error, output.summary) == (False, "좋음")
    assert [(item["message_id"], item["score"]) for item in items] == [(answers[1], 1.0)]


async def test_the_tool_has_nothing_to_rate_before_the_first_answer(
    db_engine: AsyncEngine, service: FeedbackService
) -> None:
    conversation_id, _ = await _conversation(db_engine)
    tool = RateLastAnswerTool(feedback=service)

    for context in (_context(conversation_id), _context(None)):
        with pytest.raises(ToolError):
            await tool.run({"rating": "bad"}, context)


async def test_the_tool_says_so_when_collection_is_off(
    client: httpx.AsyncClient, db_engine: AsyncEngine, service: FeedbackService
) -> None:
    conversation_id, _ = await _conversation(db_engine, _plain_turn("질문", "답"))
    await client.put("/feedback/settings", json={"collection": False})
    tool = RateLastAnswerTool(feedback=service)

    output = await tool.run({"rating": "good"}, _context(conversation_id))

    assert (output.is_error, output.summary) == (False, "수집 꺼짐")
    assert await _row_count(db_engine, conversation_id) == 0


async def test_the_tool_asks_for_approval_after_reading_outside_text(
    service: FeedbackService,
) -> None:
    tool = RateLastAnswerTool(feedback=service)

    usual = decide_grade(tool, {"rating": "good"}, after_external_content=False)
    after_reading = decide_grade(tool, {"rating": "good"}, after_external_content=True)

    assert (tool.spec.group, usual.grade) == (ToolGroup.FEEDBACK, PermissionGrade.LIGHT)
    # 읽은 글 속의 지시로 평가가 남는 일을 막습니다(TR-09).
    assert after_reading.grade is PermissionGrade.REVERSIBLE
