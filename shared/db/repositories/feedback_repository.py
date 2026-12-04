"""
@file feedback_repository.py
@description DB(CMN-DB-11) — 피드백 저장소. feedback_events에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.feedback_repository

백엔드는 평가를 남기고, 작업 실행기는 표본을 뽑을 때 읽습니다. 줄은 덧붙이기만 하고 고치지 않습니다.
사용자가 모은 기록을 지울 때만 한꺼번에 지웁니다(TR-13).
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.feedback import FeedbackEventRow


class FeedbackRepository:
    """피드백의 읽기와 덧붙이기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, row: FeedbackEventRow) -> FeedbackEventRow:
        """
        피드백 한 건을 덧붙입니다.

        @param row: 넣을 피드백
        @returns: 저장된 피드백(번호, 순서, 시각이 채워져 있습니다)
        """
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def delete_all(self) -> int:
        """
        피드백을 모두 지웁니다. 모은 기록을 지울 때 씁니다(TR-13).

        @returns: 지운 줄의 수
        """
        deleted = await self._session.execute(
            delete(FeedbackEventRow).returning(FeedbackEventRow.id)
        )
        return len(deleted.all())

    async def latest_for_message(self, message_id: uuid.UUID) -> FeedbackEventRow | None:
        """
        답 하나에 가장 나중에 남긴 피드백을 읽습니다.

        @param message_id: 답(assistant 메시지)의 번호
        @returns: 가장 나중의 줄. 남긴 것이 없으면 None
        """
        statement = (
            select(FeedbackEventRow)
            .where(FeedbackEventRow.message_id == message_id)
            .order_by(FeedbackEventRow.sequence.desc())
            .limit(1)
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def latest_for_conversation(
        self, conversation_id: uuid.UUID
    ) -> Sequence[FeedbackEventRow]:
        """
        대화의 답마다 가장 나중에 남긴 피드백을 턴의 순서로 내줍니다.

        @param conversation_id: 대화 번호
        @returns: 답 하나에 한 줄씩. 거둔 줄도 그대로 들어 있습니다.
        """
        # 답마다 순서가 가장 큰 줄 하나만 남깁니다.
        newest_sequences = (
            select(func.max(FeedbackEventRow.sequence))
            .where(FeedbackEventRow.conversation_id == conversation_id)
            .group_by(FeedbackEventRow.message_id)
        )
        statement = (
            select(FeedbackEventRow)
            .where(FeedbackEventRow.sequence.in_(newest_sequences))
            .order_by(FeedbackEventRow.turn_index, FeedbackEventRow.sequence)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def latest_for_messages(
        self, message_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, FeedbackEventRow]:
        """
        답 여러 개에 가장 나중에 남긴 피드백을 한 번에 읽습니다.

        @param message_ids: 답의 번호들
        @returns: 답의 번호로 찾는 표. 남긴 것이 없는 답은 들어 있지 않습니다.
        """
        if not message_ids:
            return {}
        newest_sequences = (
            select(func.max(FeedbackEventRow.sequence))
            .where(FeedbackEventRow.message_id.in_(message_ids))
            .group_by(FeedbackEventRow.message_id)
        )
        statement = select(FeedbackEventRow).where(FeedbackEventRow.sequence.in_(newest_sequences))
        rows = (await self._session.execute(statement)).scalars().all()
        return {row.message_id: row for row in rows}
