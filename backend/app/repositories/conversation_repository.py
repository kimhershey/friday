"""
@file conversation_repository.py
@description 대화(SVC-CONV-03) — 대화 저장소. conversations와 messages에 닿는 코드는 여기에만 둡니다.
@module backend.app.repositories.conversation_repository

메시지는 하네스의 표준 메시지를 그대로 담고 꺼냅니다. 한 턴의 메시지는 한 번에 더해
대화 안의 순서와 다음 턴 번호가 어긋나지 않게 합니다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness.messages import Message, Role, Trust
from shared.db.tables.conversations import ConversationRow, MessageRow


@dataclass(frozen=True)
class StoredMessage:
    """
    저장된 메시지 하나.

    @param id: 메시지 번호
    @param message: 표준 메시지
    @param turn_index: 몇 번째 턴의 메시지인지
    @param created_at: 저장한 시각
    """

    id: uuid.UUID
    message: Message
    turn_index: int
    created_at: datetime


def _to_stored(row: MessageRow) -> StoredMessage:
    """테이블의 줄을 표준 메시지로 되돌립니다."""
    return StoredMessage(
        id=row.id,
        message=Message.model_validate(row.content),
        turn_index=row.turn_index,
        created_at=row.created_at,
    )


class ConversationRepository:
    """대화와 메시지의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self) -> ConversationRow:
        """빈 대화를 만듭니다."""
        conversation = ConversationRow()
        self._session.add(conversation)
        await self._session.flush()
        await self._session.refresh(conversation)
        return conversation

    async def get(self, conversation_id: uuid.UUID) -> ConversationRow | None:
        """대화 하나를 읽습니다."""
        return await self._session.get(ConversationRow, conversation_id)

    async def list_recent(self, *, limit: int, offset: int) -> Sequence[ConversationRow]:
        """
        대화를 최근에 쓴 것부터 내줍니다.

        @param limit: 한 번에 읽을 수
        @param offset: 건너뛸 수
        """
        statement = (
            select(ConversationRow)
            .order_by(ConversationRow.updated_at.desc(), ConversationRow.id)
            .limit(limit)
            .offset(offset)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def delete(self, conversation_id: uuid.UUID) -> bool:
        """
        대화와 그 메시지를 지웁니다.

        @returns 지운 것이 있으면 True
        """
        result = await self._session.execute(
            delete(ConversationRow)
            .where(ConversationRow.id == conversation_id)
            .returning(ConversationRow.id)
        )
        return result.scalar_one_or_none() is not None

    async def list_messages(
        self, conversation_id: uuid.UUID, *, last: int | None = None, from_turn: int = 0
    ) -> list[StoredMessage]:
        """
        대화의 메시지를 오래된 것부터 내줍니다.

        @param conversation_id: 대화 번호
        @param last: 마지막 몇 개만 읽을지. None이면 모두 읽습니다.
        @param from_turn: 이 번호의 턴부터 읽습니다. 요약에 들어간 앞부분을 건너뛸 때 씁니다.
        """
        statement = select(MessageRow).where(
            MessageRow.conversation_id == conversation_id, MessageRow.turn_index >= from_turn
        )
        if last is None:
            rows = (await self._session.execute(statement.order_by(MessageRow.position))).scalars()
            return [_to_stored(row) for row in rows]

        # 마지막 몇 개: 뒤에서부터 읽은 다음 순서를 되돌립니다.
        newest_first = statement.order_by(MessageRow.position.desc()).limit(last)
        rows_desc = (await self._session.execute(newest_first)).scalars().all()
        return [_to_stored(row) for row in reversed(rows_desc)]

    async def set_recorded(
        self, conversation_id: uuid.UUID, *, recorded: bool
    ) -> ConversationRow | None:
        """
        대화를 기록하지 않는 대화로 정하거나 되돌립니다(TR-13).

        @returns 바뀐 대화. 대화가 없으면 None
        """
        conversation = await self._session.get(ConversationRow, conversation_id)
        if conversation is None:
            return None
        conversation.recorded = recorded
        await self._session.flush()
        await self._session.refresh(conversation)
        return conversation

    async def get_message(self, message_id: uuid.UUID) -> MessageRow | None:
        """메시지 하나를 읽습니다. 어느 대화의 몇 번째 턴인지 알아볼 때 씁니다."""
        return await self._session.get(MessageRow, message_id)

    async def get_messages(self, message_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, MessageRow]:
        """
        메시지 여러 개를 한 번에 읽습니다.

        @param message_ids: 메시지의 번호들
        @returns: 번호로 찾는 표. 없는 메시지는 들어 있지 않습니다.
        """
        if not message_ids:
            return {}
        statement = select(MessageRow).where(MessageRow.id.in_(message_ids))
        rows = (await self._session.execute(statement)).scalars().all()
        return {row.id: row for row in rows}

    async def turn_questions(
        self, turns: Sequence[tuple[uuid.UUID, int]]
    ) -> dict[tuple[uuid.UUID, int], str]:
        """
        턴마다 사용자가 한 말을 한 번에 읽습니다. 표본의 질문으로 씁니다.

        @param turns: (대화 번호, 턴 번호)들
        @returns: (대화 번호, 턴 번호)로 찾는 표. 사용자의 말이 없는 턴은 들어 있지 않습니다.
        """
        if not turns:
            return {}
        statement = (
            select(MessageRow.conversation_id, MessageRow.turn_index, MessageRow.plain_text)
            .where(
                tuple_(MessageRow.conversation_id, MessageRow.turn_index).in_(turns),
                MessageRow.role == Role.USER.value,
            )
            .order_by(MessageRow.position.desc())
        )
        questions: dict[tuple[uuid.UUID, int], str] = {}
        # 순서를 거꾸로 읽어, 턴의 첫 말이 마지막에 남게 합니다.
        for conversation_id, turn_index, plain_text in (
            await self._session.execute(statement)
        ).all():
            questions[(conversation_id, turn_index)] = plain_text
        return questions

    async def last_answer(self, conversation_id: uuid.UUID) -> MessageRow | None:
        """
        대화에서 가장 나중에 한 답을 읽습니다.

        @param conversation_id: 대화 번호
        @returns: 글이 있는 마지막 assistant 메시지. 없으면 None
        """
        statement = (
            select(MessageRow)
            .where(
                MessageRow.conversation_id == conversation_id,
                MessageRow.role == Role.ASSISTANT.value,
                MessageRow.plain_text != "",
            )
            .order_by(MessageRow.position.desc())
            .limit(1)
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def turn_answer(self, conversation_id: uuid.UUID, turn_index: int) -> MessageRow | None:
        """
        턴 하나에서 사용자에게 한 답을 읽습니다. 끊긴 답을 이어 말한 뒤 고쳐 적을 때 씁니다.

        @param conversation_id: 대화 번호
        @param turn_index: 턴의 번호
        @returns: 그 턴의 글이 있는 마지막 assistant 메시지. 없으면 None
        """
        statement = (
            select(MessageRow)
            .where(
                MessageRow.conversation_id == conversation_id,
                MessageRow.turn_index == turn_index,
                MessageRow.role == Role.ASSISTANT.value,
                MessageRow.plain_text != "",
            )
            .order_by(MessageRow.position.desc())
            .limit(1)
            .with_for_update()
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def rewrite_message(self, row: MessageRow, message: Message) -> None:
        """
        저장된 메시지의 내용을 바꿔 적습니다.

        @param row: 바꿀 줄
        @param message: 새 내용
        """
        row.plain_text = message.plain_text
        row.content = message.model_dump(mode="json")
        await self._session.flush()

    async def turn_read_external(self, conversation_id: uuid.UUID, turn_index: int) -> bool:
        """
        턴 하나에 밖에서 읽은 글(믿지 않는 메시지)이 들어 있는지 봅니다.

        @param conversation_id: 대화 번호
        @param turn_index: 턴의 번호
        """
        statement = select(func.count()).where(
            MessageRow.conversation_id == conversation_id,
            MessageRow.turn_index == turn_index,
            MessageRow.trust == Trust.UNTRUSTED.value,
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count > 0

    async def set_summary(
        self,
        conversation_id: uuid.UUID,
        *,
        summary: str,
        summarized_turns: int,
        expected_turns: int,
    ) -> bool:
        """
        대화의 요약과, 요약에 들어간 턴의 수를 바꿉니다.

        @param summary: 새 요약
        @param summarized_turns: 요약에 들어간 턴의 수
        @param expected_turns: 요약을 만들기 시작할 때의 값. 그사이 다른 요약이 저장됐으면 바꾸지 않습니다.
        @returns 바꿨으면 True
        """
        statement = (
            update(ConversationRow)
            .where(
                ConversationRow.id == conversation_id,
                ConversationRow.summarized_turns == expected_turns,
            )
            # 요약은 대화를 나눈 것이 아니므로 마지막으로 나눈 시각은 그대로 둡니다.
            .values(
                summary=summary,
                summarized_turns=summarized_turns,
                updated_at=ConversationRow.updated_at,
            )
            .returning(ConversationRow.id)
        )
        return (await self._session.execute(statement)).scalar_one_or_none() is not None

    async def append_turn(
        self,
        conversation_id: uuid.UUID,
        messages: Sequence[Message],
        *,
        turn_index: int,
        title: str | None,
    ) -> list[StoredMessage]:
        """
        턴 하나의 메시지를 대화 끝에 더하고 다음 턴 번호를 올립니다.

        @param conversation_id: 대화 번호
        @param messages: 더할 메시지(이번 입력, 모델의 답, 도구 결과 순서)
        @param turn_index: 이 턴의 번호
        @param title: 대화에 제목이 없을 때 붙일 제목
        @returns 저장된 메시지
        @raises LookupError 대화가 없을 때(도중에 지워진 경우)
        """
        # 대화 줄을 잠가 같은 대화에 두 턴이 동시에 더해지지 않게 합니다.
        locked = select(ConversationRow).where(ConversationRow.id == conversation_id)
        conversation = (await self._session.execute(locked.with_for_update())).scalar_one_or_none()
        if conversation is None:
            raise LookupError("대화가 없습니다")

        count_statement = select(func.count()).where(MessageRow.conversation_id == conversation_id)
        next_position = (await self._session.execute(count_statement)).scalar_one()

        rows: list[MessageRow] = []
        for offset, message in enumerate(messages):
            row = MessageRow(
                conversation_id=conversation_id,
                position=next_position + offset,
                turn_index=turn_index,
                role=message.role.value,
                source=message.source.value,
                trust=message.trust.value,
                plain_text=message.plain_text,
                content=message.model_dump(mode="json"),
            )
            self._session.add(row)
            rows.append(row)

        conversation.next_turn_index = max(conversation.next_turn_index, turn_index + 1)
        conversation.updated_at = func.now()
        if conversation.title is None and title:
            conversation.title = title

        await self._session.flush()
        for row in rows:
            await self._session.refresh(row)
        return [_to_stored(row) for row in rows]
