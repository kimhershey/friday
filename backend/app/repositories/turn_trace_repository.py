"""
@file turn_trace_repository.py
@description 대화(SVC-CONV-03) — 턴 실행 기록 저장소. turn_traces에 닿는 코드는 여기에만 둡니다.
@module backend.app.repositories.turn_trace_repository
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from harness.loop.trace import TurnTrace
from shared.db.tables.conversations import ConversationRow, TurnTraceRow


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
