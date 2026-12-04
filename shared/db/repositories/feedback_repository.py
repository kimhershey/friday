"""
@file feedback_repository.py
@description DB(CMN-DB-11) — 피드백 저장소. feedback_events에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.feedback_repository

백엔드는 평가를 남기고, 작업 실행기는 자동 점수를 남깁니다(TR-10). 줄은 덧붙이기만 하고 고치지 않습니다.
사용자가 모은 기록을 지울 때만 한꺼번에 지웁니다(TR-13).

사용자가 남긴 줄과 자동 점수의 줄은 출처로 가릅니다. 답 하나의 표본을 정하는 줄은, 사용자가 남긴
것이 있으면(거둔 것은 빼고) 그것이고, 없으면 가장 나중의 자동 점수입니다.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.feedback import FeedbackEventRow
from shared.domain.feedback import AUTO_ORIGINS, USER_ORIGINS, FeedbackKind

_USER_ORIGIN_VALUES = tuple(sorted(origin.value for origin in USER_ORIGINS))
_AUTO_ORIGIN_VALUES = tuple(sorted(origin.value for origin in AUTO_ORIGINS))


def deciding_feedback(
    user_row: FeedbackEventRow | None, auto_row: FeedbackEventRow | None
) -> FeedbackEventRow | None:
    """
    답 하나의 표본을 정하는 줄을 고릅니다. 사용자가 직접 남긴 것이 항상 우선합니다.

    @param user_row: 사용자가 가장 나중에 남긴 줄. 없으면 None
    @param auto_row: 가장 나중의 자동 점수. 없으면 None
    @returns: 사용자가 남긴 줄(거둔 것이 아닐 때), 아니면 자동 점수. 둘 다 없으면 None
    """
    has_user_feedback = user_row is not None and user_row.kind != FeedbackKind.WITHDRAWAL.value
    if has_user_feedback:
        return user_row
    return auto_row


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
        답 하나에 사용자가 가장 나중에 남긴 피드백을 읽습니다. 자동 점수는 보지 않습니다.

        @param message_id: 답(assistant 메시지)의 번호
        @returns: 가장 나중의 줄. 남긴 것이 없으면 None
        """
        return (await self._latest([message_id], _USER_ORIGIN_VALUES)).get(message_id)

    async def latest_auto_for_message(self, message_id: uuid.UUID) -> FeedbackEventRow | None:
        """
        답 하나에 가장 나중에 매긴 자동 점수를 읽습니다(TR-10).

        @param message_id: 답(assistant 메시지)의 번호
        @returns: 가장 나중의 자동 점수. 없으면 None
        """
        return (await self._latest([message_id], _AUTO_ORIGIN_VALUES)).get(message_id)

    async def latest_for_conversation(
        self, conversation_id: uuid.UUID
    ) -> Sequence[FeedbackEventRow]:
        """
        대화의 답마다 사용자가 가장 나중에 남긴 피드백을 턴의 순서로 내줍니다. 자동 점수는 보지 않습니다.

        @param conversation_id: 대화 번호
        @returns: 답 하나에 한 줄씩. 거둔 줄도 그대로 들어 있습니다.
        """
        # 답마다 순서가 가장 큰 줄 하나만 남깁니다.
        newest_sequences = (
            select(func.max(FeedbackEventRow.sequence))
            .where(
                FeedbackEventRow.conversation_id == conversation_id,
                FeedbackEventRow.origin.in_(_USER_ORIGIN_VALUES),
            )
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
        답 여러 개에 사용자가 가장 나중에 남긴 피드백을 한 번에 읽습니다. 자동 점수는 보지 않습니다.

        @param message_ids: 답의 번호들
        @returns: 답의 번호로 찾는 표. 남긴 것이 없는 답은 들어 있지 않습니다.
        """
        return await self._latest(message_ids, _USER_ORIGIN_VALUES)

    async def latest_auto_for_messages(
        self, message_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, FeedbackEventRow]:
        """
        답 여러 개에 가장 나중에 매긴 자동 점수를 한 번에 읽습니다(TR-10).

        @param message_ids: 답의 번호들
        @returns: 답의 번호로 찾는 표. 자동 점수가 없는 답은 들어 있지 않습니다.
        """
        return await self._latest(message_ids, _AUTO_ORIGIN_VALUES)

    async def deciding_for_messages(
        self, message_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, FeedbackEventRow]:
        """
        답마다 표본을 정하는 줄을 한 번에 읽습니다. 사용자가 남긴 것이 있으면 그것, 없으면 자동 점수입니다.

        @param message_ids: 답의 번호들
        @returns: 답의 번호로 찾는 표. 정하는 줄이 없는 답은 들어 있지 않습니다.
        """
        user_rows = await self.latest_for_messages(message_ids)
        auto_rows = await self.latest_auto_for_messages(message_ids)
        deciding: dict[uuid.UUID, FeedbackEventRow] = {}
        for message_id in message_ids:
            row = deciding_feedback(user_rows.get(message_id), auto_rows.get(message_id))
            if row is not None:
                deciding[message_id] = row
        return deciding

    async def _latest(
        self, message_ids: Sequence[uuid.UUID], origins: Sequence[str]
    ) -> dict[uuid.UUID, FeedbackEventRow]:
        """답마다, 고른 출처의 줄 가운데 가장 나중의 것을 읽습니다."""
        if not message_ids:
            return {}
        newest_sequences = (
            select(func.max(FeedbackEventRow.sequence))
            .where(
                FeedbackEventRow.message_id.in_(message_ids),
                FeedbackEventRow.origin.in_(origins),
            )
            .group_by(FeedbackEventRow.message_id)
        )
        statement = select(FeedbackEventRow).where(FeedbackEventRow.sequence.in_(newest_sequences))
        rows = (await self._session.execute(statement)).scalars().all()
        return {row.message_id: row for row in rows}
