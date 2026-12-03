"""
@file export_read_repository.py
@description DB(CMN-DB-13) — 학습 데이터를 내보낼 때 읽는 것들. 확정한 표본을 질문과 답의 쌍으로 내줍니다(TR-06, TR-12).
@module shared.db.repositories.export_read_repository

백엔드는 내보내기 전의 미리 보기에, 작업 실행기는 묶음을 만들 때 씁니다. 작업 실행기는 백엔드의
저장소를 가져다 쓸 수 없어서, 내보내기에 필요한 읽기만 여기에 따로 둡니다. 쓰지는 않습니다.
기록하지 않는 대화의 표본은 내주지 않습니다(TR-13).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.repositories.feedback_repository import FeedbackRepository
from shared.db.tables.conversations import ConversationRow, MessageRow
from shared.db.tables.feedback import TrainingSampleRow
from shared.domain.feedback import FeedbackKind, SampleStatus

_USER_ROLE = "user"


@dataclass(frozen=True)
class ConfirmedPair:
    """
    확정한 표본 하나를 질문과 답으로 펼친 값.

    @param sample_id: 표본의 번호
    @param message_id: 답(assistant 메시지)의 번호
    @param conversation_id: 답이 든 대화
    @param turn_index: 답의 턴
    @param question: 사용자가 한 말
    @param answer: 프라이데이가 한 원래의 답
    @param corrected_text: 고친 답. 없으면 None
    @param score: 표본의 점수
    @param answered_at: 답한 시각
    """

    sample_id: uuid.UUID
    message_id: uuid.UUID
    conversation_id: uuid.UUID
    turn_index: int
    question: str
    answer: str
    corrected_text: str | None
    score: float
    answered_at: datetime

    @property
    def output(self) -> str:
        """표본의 답. 고친 답이 있으면 고친 글입니다."""
        if self.corrected_text is not None:
            return self.corrected_text
        return self.answer


class ExportReadRepository:
    """내보내기가 읽는 표본의 쌍."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_confirmed(self) -> int:
        """확정한 표본의 수를 셉니다."""
        statement = (
            select(func.count())
            .select_from(TrainingSampleRow)
            .join(ConversationRow, ConversationRow.id == TrainingSampleRow.conversation_id)
            .where(
                TrainingSampleRow.status == SampleStatus.CONFIRMED.value,
                ConversationRow.recorded.is_(True),
            )
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count

    async def confirmed_pairs(
        self, *, limit: int, offset: int = 0, newest_first: bool = False
    ) -> list[ConfirmedPair]:
        """
        확정한 표본을 질문과 답의 쌍으로 내줍니다.

        @param limit: 한 번에 내줄 수
        @param offset: 건너뛸 수
        @param newest_first: True면 가장 나중에 바뀐 것부터, False면 만든 순서대로
        @returns: 쌍의 목록. 답이 사라진 표본은 들어 있지 않습니다.
        """
        first_order: ColumnElement[datetime] = TrainingSampleRow.created_at.asc()
        if newest_first:
            first_order = TrainingSampleRow.updated_at.desc()
        statement = (
            select(TrainingSampleRow, MessageRow)
            .join(ConversationRow, ConversationRow.id == TrainingSampleRow.conversation_id)
            .join(MessageRow, MessageRow.id == TrainingSampleRow.message_id)
            .where(
                TrainingSampleRow.status == SampleStatus.CONFIRMED.value,
                ConversationRow.recorded.is_(True),
            )
            .order_by(first_order, TrainingSampleRow.id)
            .limit(limit)
            .offset(offset)
        )
        rows = (await self._session.execute(statement)).all()
        if not rows:
            return []

        # 질문과 고친 답을 한 번씩에 읽어 붙입니다.
        questions = await self._questions(
            [(sample.conversation_id, sample.turn_index) for sample, _ in rows]
        )
        feedback = await FeedbackRepository(self._session).latest_for_messages(
            [sample.message_id for sample, _ in rows]
        )
        pairs: list[ConfirmedPair] = []
        for sample, answer in rows:
            latest = feedback.get(sample.message_id)
            corrected_text: str | None = None
            if latest is not None and latest.kind == FeedbackKind.CORRECTION.value:
                corrected_text = latest.corrected_text
            pairs.append(
                ConfirmedPair(
                    sample_id=sample.id,
                    message_id=sample.message_id,
                    conversation_id=sample.conversation_id,
                    turn_index=sample.turn_index,
                    question=questions.get((sample.conversation_id, sample.turn_index), ""),
                    answer=answer.plain_text,
                    corrected_text=corrected_text,
                    score=sample.score,
                    answered_at=answer.created_at,
                )
            )
        return pairs

    async def _questions(
        self, turns: Sequence[tuple[uuid.UUID, int]]
    ) -> dict[tuple[uuid.UUID, int], str]:
        """턴마다 사용자가 처음 한 말을 읽습니다."""
        statement = (
            select(MessageRow.conversation_id, MessageRow.turn_index, MessageRow.plain_text)
            .where(
                tuple_(MessageRow.conversation_id, MessageRow.turn_index).in_(turns),
                MessageRow.role == _USER_ROLE,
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
