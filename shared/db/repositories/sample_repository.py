"""
@file sample_repository.py
@description DB(CMN-DB-12) — 학습 표본 저장소. training_samples에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.sample_repository

백엔드는 표본을 뽑고 검토 화면에 내주며, 작업 실행기는 내보낼 때 확정한 표본을 읽습니다.
기록하지 않는 대화의 표본은 목록과 수에서 뺍니다(TR-13).
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.conversations import ConversationRow
from shared.db.tables.feedback import TrainingSampleRow
from shared.domain.feedback import SampleStatus


class SampleRepository:
    """학습 표본의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, sample_id: uuid.UUID) -> TrainingSampleRow | None:
        """표본 하나를 읽습니다. 기록하지 않는 대화의 것은 없는 것으로 봅니다."""
        statement = (
            select(TrainingSampleRow)
            .join(ConversationRow, ConversationRow.id == TrainingSampleRow.conversation_id)
            .where(TrainingSampleRow.id == sample_id, ConversationRow.recorded.is_(True))
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def get_by_message(self, message_id: uuid.UUID) -> TrainingSampleRow | None:
        """
        답 하나의 표본을 읽습니다.

        @param message_id: 답(assistant 메시지)의 번호
        @returns: 표본. 없으면 None
        """
        statement = select(TrainingSampleRow).where(TrainingSampleRow.message_id == message_id)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def add(self, row: TrainingSampleRow) -> TrainingSampleRow:
        """표본 하나를 넣습니다."""
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete_by_message(self, message_id: uuid.UUID) -> None:
        """답 하나의 표본을 지웁니다. 없으면 아무 일도 하지 않습니다."""
        await self._session.execute(
            delete(TrainingSampleRow).where(TrainingSampleRow.message_id == message_id)
        )

    async def delete_all(self) -> int:
        """
        표본을 상태를 가리지 않고 모두 지웁니다. 모은 기록을 지울 때 씁니다(TR-13).

        @returns: 지운 표본의 수
        """
        deleted = await self._session.execute(
            delete(TrainingSampleRow).returning(TrainingSampleRow.id)
        )
        return len(deleted.all())

    async def has_other_with_hash(self, pair_hash: str, *, message_id: uuid.UUID) -> bool:
        """
        질문과 답이 같은 다른 표본이 제외되지 않은 채 있는지 봅니다.

        @param pair_hash: 쌍의 해시
        @param message_id: 지금 보고 있는 답. 이 답의 표본은 세지 않습니다.
        """
        statement = (
            select(TrainingSampleRow.id)
            .where(
                TrainingSampleRow.pair_hash == pair_hash,
                TrainingSampleRow.message_id != message_id,
                TrainingSampleRow.status != SampleStatus.EXCLUDED.value,
            )
            .limit(1)
        )
        return (await self._session.execute(statement)).first() is not None

    async def list_by_status(
        self, statuses: Sequence[SampleStatus], *, limit: int, offset: int
    ) -> Sequence[TrainingSampleRow]:
        """
        상태가 맞는 표본을 가장 나중에 바뀐 것부터 내줍니다.

        @param statuses: 볼 상태들
        @param limit: 한 번에 내줄 수
        @param offset: 건너뛸 수
        """
        statement = (
            select(TrainingSampleRow)
            .join(ConversationRow, ConversationRow.id == TrainingSampleRow.conversation_id)
            .where(
                TrainingSampleRow.status.in_([status.value for status in statuses]),
                ConversationRow.recorded.is_(True),
            )
            .order_by(TrainingSampleRow.updated_at.desc(), TrainingSampleRow.id)
            .limit(limit)
            .offset(offset)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def count_by_status(self) -> dict[SampleStatus, int]:
        """상태마다 표본의 수를 셉니다. 없는 상태는 0입니다."""
        statement = (
            select(TrainingSampleRow.status, func.count())
            .join(ConversationRow, ConversationRow.id == TrainingSampleRow.conversation_id)
            .where(ConversationRow.recorded.is_(True))
            .group_by(TrainingSampleRow.status)
        )
        counts = dict.fromkeys(SampleStatus, 0)
        for status_value, count in (await self._session.execute(statement)).all():
            counts[SampleStatus(status_value)] = count
        return counts
