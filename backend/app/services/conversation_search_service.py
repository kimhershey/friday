"""
@file conversation_search_service.py
@description service 계층(SVC-CONV) — 지난 대화에서 낱말이 든 턴을 찾아, 사용자가 한 말과 프라이데이의 답을 내줍니다.
@module backend.app.services.conversation_search_service

컨텍스트에서 밀려난 옛 대화는 요약으로만 남아, 모델은 "지난번에 알려 준 그 식당 이름"을 다시 말하지 못합니다.
이 서비스는 저장된 대화(PostgreSQL)에서 그 턴을 낱말로 찾아 줍니다. 임베딩이나 벡터는 쓰지 않습니다.
지금 대화에서 모델이 이미 보고 있는 최근 턴은 찾지 않습니다. 도구 결과와 이벤트로 들어온 글도 보지 않습니다.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from backend.app.repositories.conversation_repository import ConversationRepository, FoundLine
from backend.app.services.search_words import split_search_words
from harness.messages import Role
from shared.db.engine import SessionFactory, session_scope

# 한 번에 내주는 턴의 최대 수.
MAX_FOUND_TURNS = 5
# 말 하나에서 보이는 글의 최대 길이(글자). 낱말이 든 자리의 앞뒤를 보입니다.
MAX_EXCERPT_CHARACTERS = 240
# 낱말 앞에 보이는 글의 길이(글자).
_LEAD_CHARACTERS = 60
_ELLIPSIS = "…"

# 낱말로 찾을 때 빼는 말: 자기를 가리키는 말과 "지난번에 말한"처럼 찾으라는 말.
_SKIPPED_WORDS = frozenset(
    {
        "나",
        "내",
        "저",
        "제",
        "사용자",
        "프라이데이",
        "지난",
        "지난번",
        "저번",
        "전에",
        "예전",
        "아까",
        "대화",
        "이야기",
        "얘기",
        "말한",
        "말했던",
        "했던",
        "알려",
        "알려준",
        "내용",
    }
)


@dataclass(frozen=True)
class FoundExchange:
    """
    지난 대화에서 찾은 턴 하나.

    @param title: 그 대화의 제목. 없으면 None
    @param spoken_at: 그 턴을 저장한 시각(UTC)
    @param question: 사용자가 한 말(낱말이 든 자리의 앞뒤). 없으면 빈 글
    @param answer: 프라이데이의 답(낱말이 든 자리의 앞뒤). 없으면 빈 글
    """

    title: str | None
    spoken_at: datetime
    question: str
    answer: str


def excerpt(text: str, words: list[str]) -> str:
    """
    글에서 낱말이 처음 나오는 자리의 앞뒤를 잘라 보입니다. 낱말이 없으면 글의 앞부분을 보입니다.

    @param text: 말의 글
    @param words: 찾은 낱말
    @returns: 길어야 MAX_EXCERPT_CHARACTERS자의 글. 자른 쪽에는 줄임표를 붙입니다.
    """
    flat = " ".join(text.split())
    if len(flat) <= MAX_EXCERPT_CHARACTERS:
        return flat

    # 1) 낱말이 처음 나오는 자리를 찾습니다.
    lowered = flat.lower()
    found_at = [at for at in (lowered.find(word.lower()) for word in words) if at >= 0]
    start = max(min(found_at, default=0) - _LEAD_CHARACTERS, 0)

    # 2) 그 자리부터 정한 길이만 보이고, 자른 쪽을 알립니다.
    end = min(start + MAX_EXCERPT_CHARACTERS, len(flat))
    head = _ELLIPSIS if start > 0 else ""
    tail = _ELLIPSIS if end < len(flat) else ""
    return f"{head}{flat[start:end]}{tail}"


def _exchange(lines: list[FoundLine], words: list[str]) -> FoundExchange:
    """턴 하나의 말들을 질문과 답으로 묶습니다. 답이 여럿이면 마지막 답(사용자에게 한 답)을 씁니다."""
    questions = [line.plain_text for line in lines if line.role == Role.USER.value]
    answers = [line.plain_text for line in lines if line.role == Role.ASSISTANT.value]
    return FoundExchange(
        title=lines[0].title,
        spoken_at=lines[0].created_at,
        question=excerpt(questions[0], words) if questions else "",
        answer=excerpt(answers[-1], words) if answers else "",
    )


class ConversationSearchService:
    """
    지난 대화 찾기 서비스.

    @param session_factory: DB 세션을 만드는 공장
    """

    def __init__(self, *, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def search(
        self, query: str, *, current_conversation_id: uuid.UUID | None = None
    ) -> list[FoundExchange]:
        """
        지난 대화에서 찾는 말이 든 턴을 찾습니다.

        @param query: 찾는 말. 낱말로 나눠, 낱말이 많이 든 턴부터 찾습니다.
        @param current_conversation_id: 지금 대화의 번호. 이 대화에서는 요약으로 접힌 앞부분만 찾습니다.
        @returns: 찾은 턴(가장 잘 맞는 것부터, 길어야 MAX_FOUND_TURNS개). 없으면 빈 목록
        """
        # 1) 찾을 낱말을 뽑습니다. 뺄 말뿐이면 적힌 말을 그대로 찾습니다.
        words = split_search_words(query, skip=_SKIPPED_WORDS)
        if not words:
            whole = " ".join(query.split())
            if len(whole) < 2:
                return []
            words = [whole]

        async with session_scope(self._session_factory) as session:
            repository = ConversationRepository(session)
            # 2) 지금 대화에서 모델이 아직 보고 있는 턴(요약에 들어가지 않은 턴)은 찾지 않습니다.
            skip_recent_of: tuple[uuid.UUID, int] | None = None
            if current_conversation_id is not None:
                current = await repository.get(current_conversation_id)
                if current is not None:
                    skip_recent_of = (current.id, current.summarized_turns)
            # 3) 낱말이 든 턴을 읽습니다.
            turns = await repository.search_turns(
                words, limit=MAX_FOUND_TURNS, skip_recent_of=skip_recent_of
            )
        return [_exchange(lines, words) for lines in turns if lines]
