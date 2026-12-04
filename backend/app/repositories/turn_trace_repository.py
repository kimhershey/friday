"""
@file turn_trace_repository.py
@description 대화(SVC-CONV-03) — 턴 실행 기록 저장소. turn_traces에 닿는 코드는 여기에만 둡니다.
@module backend.app.repositories.turn_trace_repository
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from harness.loop.trace import TurnTrace
from shared.db.tables.conversations import ConversationRow, TurnTraceRow
from shared.db.tables.feedback import FeedbackEventRow, TrainingSampleRow
from shared.domain.feedback import USER_ORIGINS, FeedbackKind, SampleStatus

_USER_ORIGIN_VALUES = tuple(sorted(origin.value for origin in USER_ORIGINS))
# 학습 묶음이나 평가 문항에 들어가는 표본의 상태. 그 턴의 입력 기록은 기한이 지나도 남깁니다.
_KEPT_SAMPLE_STATUSES = (SampleStatus.CONFIRMED.value, SampleStatus.EVAL.value)


@dataclass(frozen=True)
class StoredInput:
    """
    입력의 전문을 남긴 턴 하나.

    @param turn_id: 턴의 번호
    @param input_key: Data Storage의 저장 키
    """

    turn_id: str
    input_key: str


class TurnTraceRepository:
    """턴 실행 기록의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, trace: TurnTrace) -> None:
        """
        실행 기록 하나를 남깁니다. 같은 턴 번호가 이미 있으면 덮어씁니다.

        @param trace: 하네스의 실행 기록
        """
        conversation_id = await self._existing_conversation_id(trace.conversation_id)
        values = {
            "turn_id": trace.turn_id,
            "conversation_id": conversation_id,
            "slot": trace.slot,
            "spec_label": trace.spec_label,
            "profile_id": trace.profile_id,
            "mode": trace.mode.value,
            "outcome": trace.outcome.value,
            "stop_reason": trace.stop_reason.value if trace.stop_reason is not None else None,
            "duration_ms": trace.duration_ms,
            "trace": trace.model_dump(mode="json"),
            "started_at": trace.started_at,
        }
        statement = insert(TurnTraceRow).values(**values)
        updates = {key: value for key, value in values.items() if key != "turn_id"}
        statement = statement.on_conflict_do_update(
            index_elements=[TurnTraceRow.turn_id], set_=updates
        )
        await self._session.execute(statement)

    async def get(self, turn_id: str) -> TurnTrace | None:
        """실행 기록 하나를 읽습니다."""
        statement = select(TurnTraceRow.trace).where(TurnTraceRow.turn_id == turn_id)
        raw = (await self._session.execute(statement)).scalar_one_or_none()
        return TurnTrace.model_validate(raw) if raw is not None else None

    async def attach_input(self, turn_id: str, *, turn_index: int | None, input_key: str) -> bool:
        """
        실행 기록에 입력 전문의 저장 키와 턴 번호를 적습니다.

        @returns 적었으면 True. 그런 실행 기록이 없으면 False
        """
        statement = (
            update(TurnTraceRow)
            .where(TurnTraceRow.turn_id == turn_id)
            .values(turn_index=turn_index, input_key=input_key)
            .returning(TurnTraceRow.turn_id)
        )
        return (await self._session.execute(statement)).scalar_one_or_none() is not None

    async def input_key_of(self, turn_id: str) -> str | None:
        """턴의 입력 전문을 둔 저장 키를 읽습니다. 남기지 않았거나 지웠으면 None"""
        statement = select(TurnTraceRow.input_key).where(TurnTraceRow.turn_id == turn_id)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def inputs_of_conversation(self, conversation_id: uuid.UUID) -> Sequence[StoredInput]:
        """대화에서 입력의 전문을 남긴 턴을 모두 내줍니다."""
        statement = select(TurnTraceRow.turn_id, TurnTraceRow.input_key).where(
            TurnTraceRow.conversation_id == conversation_id, TurnTraceRow.input_key.is_not(None)
        )
        rows = (await self._session.execute(statement)).all()
        return [StoredInput(turn_id=row.turn_id, input_key=row.input_key) for row in rows]

    async def expired_inputs(self, *, before: datetime, limit: int) -> Sequence[StoredInput]:
        """
        보관 기한이 지난 입력의 전문을 오래된 것부터 내줍니다.

        사용자가 남긴 평가나 고친 답이 있는 턴과, 표본을 확정했거나 평가 문항으로 보낸 턴의 것은
        기한이 지나도 내주지 않습니다(TR-07). 자동 점수만 있는 턴의 것은 기한대로 내줍니다(TR-10).

        @param before: 이 시각보다 먼저 시작한 턴만
        @param limit: 한 번에 내줄 수
        """
        # 답마다 사용자가 가장 나중에 남긴 것이 거둔 것이 아니면, 그 턴에는 피드백이 남아 있는 것입니다.
        newest = (
            select(func.max(FeedbackEventRow.sequence))
            .where(
                FeedbackEventRow.conversation_id == TurnTraceRow.conversation_id,
                FeedbackEventRow.origin.in_(_USER_ORIGIN_VALUES),
            )
            .group_by(FeedbackEventRow.message_id)
            .correlate(TurnTraceRow)
        )
        has_feedback = (
            select(FeedbackEventRow.id)
            .where(
                FeedbackEventRow.conversation_id == TurnTraceRow.conversation_id,
                FeedbackEventRow.turn_index == TurnTraceRow.turn_index,
                FeedbackEventRow.kind != FeedbackKind.WITHDRAWAL.value,
                FeedbackEventRow.sequence.in_(newest),
            )
            .correlate(TurnTraceRow)
            .exists()
        )
        # 자동 점수의 후보를 사용자가 검토 화면에서 확정한 턴도 남깁니다.
        has_kept_sample = (
            select(TrainingSampleRow.id)
            .where(
                TrainingSampleRow.conversation_id == TurnTraceRow.conversation_id,
                TrainingSampleRow.turn_index == TurnTraceRow.turn_index,
                TrainingSampleRow.status.in_(_KEPT_SAMPLE_STATUSES),
            )
            .correlate(TurnTraceRow)
            .exists()
        )
        statement = (
            select(TurnTraceRow.turn_id, TurnTraceRow.input_key)
            .where(
                TurnTraceRow.input_key.is_not(None),
                TurnTraceRow.started_at < before,
                ~has_feedback,
                ~has_kept_sample,
            )
            .order_by(TurnTraceRow.started_at)
            .limit(limit)
        )
        rows = (await self._session.execute(statement)).all()
        return [StoredInput(turn_id=row.turn_id, input_key=row.input_key) for row in rows]

    async def stored_inputs(self, *, limit: int) -> Sequence[StoredInput]:
        """
        입력의 전문을 남긴 턴을 오래된 것부터 내줍니다. 모은 기록을 지울 때 씁니다(TR-13).

        @param limit: 한 번에 내줄 수
        """
        statement = (
            select(TurnTraceRow.turn_id, TurnTraceRow.input_key)
            .where(TurnTraceRow.input_key.is_not(None))
            .order_by(TurnTraceRow.started_at)
            .limit(limit)
        )
        rows = (await self._session.execute(statement)).all()
        return [StoredInput(turn_id=row.turn_id, input_key=row.input_key) for row in rows]

    async def clear_inputs(self, turn_ids: Sequence[str]) -> None:
        """입력의 전문을 지운 턴에서 저장 키를 비웁니다. 수치만 담은 실행 기록은 남습니다."""
        if not turn_ids:
            return
        await self._session.execute(
            update(TurnTraceRow).where(TurnTraceRow.turn_id.in_(turn_ids)).values(input_key=None)
        )

    async def delete_for_conversation(self, conversation_id: uuid.UUID) -> None:
        """대화의 실행 기록을 모두 지웁니다. 대화를 지울 때 함께 지웁니다(TR-13)."""
        await self._session.execute(
            delete(TurnTraceRow).where(TurnTraceRow.conversation_id == conversation_id)
        )

    async def _existing_conversation_id(self, raw_id: str | None) -> uuid.UUID | None:
        """기록의 대화 번호가 아직 있는 대화인지 봅니다. 도중에 지워졌으면 비워 둡니다."""
        if raw_id is None:
            return None
        try:
            conversation_id = uuid.UUID(raw_id)
        except ValueError:
            return None
        statement = select(ConversationRow.id).where(ConversationRow.id == conversation_id)
        return (await self._session.execute(statement)).scalar_one_or_none()
