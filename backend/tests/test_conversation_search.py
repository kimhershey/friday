"""
@file test_conversation_search.py
@description 지난 대화 찾기(SVC-CONV)와 그 도구(search_conversations)를 실제 PostgreSQL로 확인합니다.
@module backend.tests.test_conversation_search
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.services.conversation_search_service import (
    MAX_EXCERPT_CHARACTERS,
    MAX_FOUND_TURNS,
    ConversationSearchService,
    excerpt,
)
from backend.app.tools.base import ToolContext
from backend.app.tools.conversation_tools import SearchConversationsTool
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
from shared.db.tables.conversations import ConversationRow
from shared.domain.tools import PermissionGrade, RequestChannel

pytestmark = pytest.mark.db


def _token() -> str:
    """다른 테스트가 넣은 대화와 겹치지 않는 낱말을 만듭니다."""
    return f"낱말{uuid.uuid4().hex[:10]}"


def _turn(question: str, answer: str) -> list[Message]:
    return [user_message(question, source=Source.VOICE), assistant_message(answer)]


async def _conversation(
    db_engine: AsyncEngine, *turns: list[Message], title: str | None = None
) -> uuid.UUID:
    """대화를 만들고 턴을 차례로 넣습니다."""
    async with session_scope(create_session_factory(db_engine)) as session:
        repository = ConversationRepository(session)
        conversation = await repository.create()
        for turn_index, messages in enumerate(turns):
            await repository.append_turn(
                conversation.id, messages, turn_index=turn_index, title=title
            )
        return conversation.id


async def _fold(db_engine: AsyncEngine, conversation_id: uuid.UUID, turns: int) -> None:
    """대화의 앞부분이 요약으로 접힌 것으로 적습니다."""
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(
            update(ConversationRow)
            .where(ConversationRow.id == conversation_id)
            .values(summary="앞부분의 요약", summarized_turns=turns)
        )


@pytest.fixture
def service(db_engine: AsyncEngine) -> ConversationSearchService:
    return ConversationSearchService(session_factory=create_session_factory(db_engine))


def _context(conversation_id: uuid.UUID | None = None) -> ToolContext:
    return ToolContext(
        turn_id="t",
        conversation_id=conversation_id,
        channel=RequestChannel.VOICE,
        now=datetime(2026, 12, 21, 3, 0, tzinfo=UTC),
    )


# ── 찾기 ────────────────────────────────────────────────


async def test_a_past_turn_is_found_by_a_word_in_the_question_or_the_answer(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    place, dish = _token(), _token()
    await _conversation(
        db_engine,
        _turn(f"{place} 근처 식당 추천해 줘", f"{dish} 집을 추천합니다."),
        _turn("오늘 날씨 어때", "맑습니다."),
        title="식당 찾기",
    )

    by_question = await service.search(place)
    by_answer = await service.search(dish)

    assert [found.question for found in by_question] == [f"{place} 근처 식당 추천해 줘"]
    assert by_question[0].answer == f"{dish} 집을 추천합니다."
    assert by_question[0].title == "식당 찾기"
    assert [found.answer for found in by_answer] == [f"{dish} 집을 추천합니다."]


async def test_particles_and_asking_words_are_dropped_from_the_query(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    word = _token()
    await _conversation(db_engine, _turn(f"{word} 예약했어", "알겠습니다."))

    found = await service.search(f"지난번에 말한 {word}를")

    assert [item.question for item in found] == [f"{word} 예약했어"]


async def test_turns_with_more_of_the_words_come_first_then_newer_ones(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    first, second = _token(), _token()
    await _conversation(
        db_engine,
        _turn(f"{first} 이야기", "네."),
        _turn(f"{first} 그리고 {second}", "네."),
        _turn(f"{second} 이야기", "네."),
    )

    found = await service.search(f"{first} {second}")

    assert [item.question for item in found] == [
        f"{first} 그리고 {second}",
        f"{second} 이야기",
        f"{first} 이야기",
    ]


async def test_no_more_than_the_limit_is_returned(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    word = _token()
    turns = [_turn(f"{word} {order}번째", "네.") for order in range(MAX_FOUND_TURNS + 3)]
    await _conversation(db_engine, *turns)

    found = await service.search(word)

    assert len(found) == MAX_FOUND_TURNS
    # 같은 만큼 맞으면 새 턴부터입니다.
    assert found[0].question == f"{word} {MAX_FOUND_TURNS + 2}번째"


async def test_tool_results_and_event_notices_are_not_searched(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    word = _token()
    call = ToolCall(id="call-1", name="read_web_page", arguments={"url": "https://example.com"})
    await _conversation(
        db_engine,
        [
            user_message("그 페이지 읽어 줘", source=Source.SCREEN),
            assistant_message("", tool_calls=(call,)),
            tool_message("call-1", f"{word} 페이지", source=Source.EXTERNAL, trust=Trust.UNTRUSTED),
            assistant_message("읽었습니다."),
        ],
        [user_message(f"{word} 알림", source=Source.SYSTEM_EVENT), assistant_message("네.")],
    )

    assert await service.search(word) == []


async def test_turns_the_model_still_sees_in_this_conversation_are_left_out(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    word = _token()
    current = await _conversation(
        db_engine,
        _turn(f"{word} 옛 이야기", "네."),
        _turn(f"{word} 방금 한 이야기", "네."),
    )
    await _fold(db_engine, current, turns=1)

    in_this = await service.search(word, current_conversation_id=current)
    from_elsewhere = await service.search(word, current_conversation_id=uuid.uuid4())

    # 요약으로 접힌 앞부분만 찾고, 다른 대화에서 찾을 때는 모두 찾습니다.
    assert [item.question for item in in_this] == [f"{word} 옛 이야기"]
    assert len(from_elsewhere) == 2


async def test_like_wildcards_in_the_query_are_taken_literally(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    word = _token()
    await _conversation(db_engine, _turn(f"{word} 할인율 이야기", "네."))

    assert await service.search(f"{word[:-2]}__") == []
    assert await service.search("%%") == []


async def test_a_query_with_nothing_to_search_finds_nothing(
    service: ConversationSearchService,
) -> None:
    assert await service.search("   ") == []
    assert await service.search("나") == []


def test_a_long_line_is_cut_around_the_word() -> None:
    text = "가" * 300 + " 제주도 숙소는 바다가 보이는 곳입니다. " + "나" * 300

    shown = excerpt(text, ["제주도"])

    assert "제주도 숙소는" in shown
    assert shown.startswith("…") and shown.endswith("…")
    assert len(shown) <= MAX_EXCERPT_CHARACTERS + 2
    assert excerpt("짧은  글\n입니다", ["없는말"]) == "짧은 글 입니다"


# ── 도구 ────────────────────────────────────────────────


async def test_the_tool_tells_when_and_in_which_conversation_it_was_said(
    db_engine: AsyncEngine, service: ConversationSearchService
) -> None:
    word = _token()
    await _conversation(
        db_engine, _turn(f"{word} 숙소 어디였지", "협재 근처였습니다."), title="여행 계획"
    )
    tool = SearchConversationsTool(history=service, timezone="Asia/Seoul")

    output = await tool.run({"query": word}, _context())

    lines = output.text.splitlines()
    assert lines[0].startswith("1. ") and lines[0].endswith('대화 "여행 계획"')
    assert lines[1] == f"   사용자: {word} 숙소 어디였지"
    assert lines[2] == "   프라이데이: 협재 근처였습니다."
    assert output.summary == "1건"


async def test_the_tool_says_so_when_nothing_is_found(
    service: ConversationSearchService,
) -> None:
    tool = SearchConversationsTool(history=service, timezone="Asia/Seoul")

    output = await tool.run({"query": _token()}, _context())

    assert "찾지 못했습니다" in output.text
    assert output.summary == "0건"
    assert not output.is_error


def test_the_tool_is_a_private_lookup(service: ConversationSearchService) -> None:
    spec = SearchConversationsTool(history=service, timezone="Asia/Seoul").spec

    assert spec.base_grade is PermissionGrade.READ
    # 지난 대화에는 기록하지 않기로 한 대화도 있어, 결과를 학습 데이터로 모으지 않습니다.
    assert spec.sensitive
    assert not spec.reads_external
