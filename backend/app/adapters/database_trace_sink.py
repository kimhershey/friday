"""
@file database_trace_sink.py
@description 대화(SVC-CONV) — 하네스의 실행 기록을 DB에 남기는 어댑터입니다(HRN-LOOP-07의 저장 쪽).
@module backend.app.adapters.database_trace_sink

기록을 남기지 못해도 대화는 이어져야 하므로, 저장 오류는 로그에만 남기고 삼킵니다.
"""

import logging

from sqlalchemy.exc import SQLAlchemyError

from backend.app.repositories.turn_trace_repository import TurnTraceRepository
from harness.loop.trace import TurnTrace
from shared.db.engine import SessionFactory, session_scope

logger = logging.getLogger(__name__)


class DatabaseTraceSink:
    """
    실행 기록을 turn_traces 테이블에 남기는 저장소.

    @param session_factory: DB 세션을 만드는 공장
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def record(self, trace: TurnTrace) -> None:
        """실행 기록 하나를 남깁니다."""
        try:
            async with session_scope(self._session_factory) as session:
                await TurnTraceRepository(session).save(trace)
        except (SQLAlchemyError, OSError):
            logger.warning("턴 실행 기록을 남기지 못했습니다: %s", trace.turn_id, exc_info=True)
