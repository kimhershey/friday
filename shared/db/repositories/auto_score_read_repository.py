"""
@file auto_score_read_repository.py
@description DB(CMN-DB-16) — 자동 점수를 매길 때 읽는 것들. 아직 점수가 없는 답과, 그 턴에 남은 기록을 내줍니다(TR-10).
@module shared.db.repositories.auto_score_read_repository

작업 실행기는 백엔드의 저장소를 가져다 쓸 수 없어서, 자동 점수에 필요한 읽기만 여기에 따로 둡니다.
쓰지는 않습니다. 기록하지 않는 대화의 답은 내주지 않습니다(TR-13).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from shared.db.tables.conversations import ConversationRow, MessageRow, TurnTraceRow
from shared.db.tables.feedback import FeedbackEventRow, TrainingSampleRow
from shared.db.tables.tools import ToolExecutionRow
from shared.domain.auto_score import AutoSignal
from shared.domain.feedback import USER_ORIGINS, SampleDecider, ScoreOrigin

_USER_ROLE = "user"
_ASSISTANT_ROLE = "assistant"
# 사용자가 직접 한 말의 출처. 시스템 알림과 도구 결과는 사용자의 말로 치지 않습니다.
_SPOKEN_SOURCES = ("voice", "screen")
_UNTRUSTED = "untrusted"
_USER_ORIGIN_VALUES = tuple(sorted(origin.value for origin in USER_ORIGINS))

Turn = tuple[uuid.UUID, int]


@dataclass(frozen=True)
class TurnRunFacts:
    """
    턴 하나의 실행 기록에서 자동 신호에 쓰는 값.

    @param turn_id: 턴 번호
    @param outcome: 턴이 어떻게 끝났는지
    @param stop_reason: 한도나 오류로 멈춘 까닭. 없으면 None
    @param trace: 하네스의 실행 기록(수치만)
    """

    turn_id: str
    outcome: str
    stop_reason: str | None
    trace: dict[str, Any]


@dataclass(frozen=True)
class ToolStep:
    """
    턴에서 한 도구 호출 하나.

    @param title: 한 일의 이름
    @param outcome: 어떻게 끝났는지
    @param result_summary: 결과의 요약. 없으면 None
    """

    title: str
    outcome: str
    result_summary: str | None


@dataclass(frozen=True)
class FollowUp:
    """
    답을 들은 뒤 사용자가 이어서 한 말.

    @param text: 이어서 한 말
    @param said_at: 말한 시각
    """

    text: str
    said_at: datetime


def _is_answer() -> ColumnElement[bool]:
    """화면에 답으로 보이는 메시지(글이 있는 assistant 메시지)를 고르는 조건."""
    return and_(
        MessageRow.role == _ASSISTANT_ROLE, func.length(func.trim(MessageRow.plain_text)) > 0
    )


def _is_last_answer_of_turn() -> ColumnElement[bool]:
    """같은 턴에 더 나중의 답이 없는 메시지를 고르는 조건. 턴의 마지막 답만 점수를 매깁니다."""
    later = aliased(MessageRow)
    return ~exists().where(
        later.conversation_id == MessageRow.conversation_id,
        later.turn_index == MessageRow.turn_index,
        later.position > MessageRow.position,
        later.role == _ASSISTANT_ROLE,
        func.length(func.trim(later.plain_text)) > 0,
    )


def _has_feedback(*origins: str) -> ColumnElement[bool]:
    """그 답에 고른 출처의 줄이 있는지 보는 조건. 출처를 주지 않으면 어떤 줄이든 봅니다."""
    condition = exists().where(FeedbackEventRow.message_id == MessageRow.id)
    if origins:
        condition = condition.where(FeedbackEventRow.origin.in_(origins))
    return condition


class AutoScoreReadRepository:
    """자동 점수가 읽는 답과 턴의 기록."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def latest_message_at(self) -> datetime | None:
        """가장 나중에 생긴 메시지의 시각. 사용자가 지금 대화하는 중인지 볼 때 씁니다."""
        statement = select(func.max(MessageRow.created_at))
        latest: datetime | None = (await self._session.execute(statement)).scalar_one_or_none()
        return latest

    async def unscored_answers(self, *, before: datetime, limit: int) -> Sequence[MessageRow]:
        """
        평가도 자동 점수도 없는 답을 오래된 것부터 내줍니다.

        @param before: 이 시각보다 먼저 한 답만. 사용자가 이어서 말할 시간이 지난 답입니다.
        @param limit: 한 번에 내줄 수
        """
        statement = (
            select(MessageRow)
            .join(ConversationRow, ConversationRow.id == MessageRow.conversation_id)
            .where(
                ConversationRow.recorded.is_(True),
                _is_answer(),
                _is_last_answer_of_turn(),
                MessageRow.created_at < before,
                ~_has_feedback(),
            )
            .order_by(MessageRow.created_at, MessageRow.id)
            .limit(limit)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def count_unscored(self, *, before: datetime) -> int:
        """평가도 자동 점수도 없는 답의 수를 셉니다."""
        statement = (
            select(func.count())
            .select_from(MessageRow)
            .join(ConversationRow, ConversationRow.id == MessageRow.conversation_id)
            .where(
                ConversationRow.recorded.is_(True),
                _is_answer(),
                _is_last_answer_of_turn(),
                MessageRow.created_at < before,
                ~_has_feedback(),
            )
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count

    async def unjudged_answers(self, *, limit: int) -> Sequence[MessageRow]:
        """
        자동 신호의 점수만 있고 채점 모델의 점수는 없는 답을 오래된 것부터 내줍니다.
        사용자가 평가를 남긴 답은 채점하지 않습니다.

        @param limit: 한 번에 내줄 수
        """
        statement = (
            select(MessageRow)
            .join(ConversationRow, ConversationRow.id == MessageRow.conversation_id)
            .where(ConversationRow.recorded.is_(True), *self._unjudged_conditions())
            .order_by(MessageRow.created_at, MessageRow.id)
            .limit(limit)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def count_unjudged(self) -> int:
        """채점 모델이 아직 보지 않은 답의 수를 셉니다."""
        statement = (
            select(func.count())
            .select_from(MessageRow)
            .join(ConversationRow, ConversationRow.id == MessageRow.conversation_id)
            .where(ConversationRow.recorded.is_(True), *self._unjudged_conditions())
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count

    @staticmethod
    def _unjudged_conditions() -> tuple[ColumnElement[bool], ...]:
        """채점 모델이 볼 답을 고르는 조건."""
        return (
            _has_feedback(ScoreOrigin.AUTO_SIGNAL.value),
            ~_has_feedback(ScoreOrigin.JUDGE.value),
            ~_has_feedback(*_USER_ORIGIN_VALUES),
            # 채점 모델의 답을 읽지 못해 표시해 둔 답은 다시 보지 않습니다.
            ~exists().where(
                FeedbackEventRow.message_id == MessageRow.id,
                FeedbackEventRow.signals.contains([AutoSignal.JUDGE_UNREADABLE.value]),
            ),
            # 사용자가 검토 화면에서 이미 정한 표본은 점수를 바꾸지 않습니다.
            ~exists().where(
                TrainingSampleRow.message_id == MessageRow.id,
                TrainingSampleRow.decided_by == SampleDecider.USER.value,
            ),
        )

    async def follow_ups(self, turns: Sequence[Turn]) -> dict[Turn, FollowUp]:
        """
        턴마다, 바로 다음 턴에 사용자가 직접 한 첫 말을 읽습니다.

        @param turns: (대화 번호, 턴 번호)들
        @returns: 앞의 턴으로 찾는 표. 다음 턴이 없으면 들어 있지 않습니다.
        """
        if not turns:
            return {}
        next_turns = [(conversation_id, turn_index + 1) for conversation_id, turn_index in turns]
        statement = (
            select(
                MessageRow.conversation_id,
                MessageRow.turn_index,
                MessageRow.plain_text,
                MessageRow.created_at,
            )
            .where(
                tuple_(MessageRow.conversation_id, MessageRow.turn_index).in_(next_turns),
                MessageRow.role == _USER_ROLE,
                MessageRow.source.in_(_SPOKEN_SOURCES),
                func.length(func.trim(MessageRow.plain_text)) > 0,
            )
            .order_by(MessageRow.position.desc())
        )
        follow_ups: dict[Turn, FollowUp] = {}
        for conversation_id, turn_index, plain_text, created_at in (
            await self._session.execute(statement)
        ).all():
            follow_ups[(conversation_id, turn_index - 1)] = FollowUp(
                text=plain_text, said_at=created_at
            )
        return follow_ups

    async def turns_with_external(self, turns: Sequence[Turn]) -> set[Turn]:
        """
        밖에서 읽은 글(믿지 않는 메시지)이 든 턴을 고릅니다. 그런 턴의 표본은 사용자의 확인을 거칩니다.

        @param turns: (대화 번호, 턴 번호)들
        """
        if not turns:
            return set()
        statement = (
            select(MessageRow.conversation_id, MessageRow.turn_index)
            .where(
                tuple_(MessageRow.conversation_id, MessageRow.turn_index).in_(turns),
                MessageRow.trust == _UNTRUSTED,
            )
            .distinct()
        )
        rows = (await self._session.execute(statement)).all()
        return {(conversation_id, turn_index) for conversation_id, turn_index in rows}

    async def turn_runs(self, turns: Sequence[Turn]) -> dict[Turn, TurnRunFacts]:
        """
        턴마다 실행 기록을 읽습니다. 같은 턴에 여러 개면 가장 나중의 것을 씁니다.

        @param turns: (대화 번호, 턴 번호)들
        @returns: 턴으로 찾는 표. 실행 기록이 없는 턴은 들어 있지 않습니다.
        """
        if not turns:
            return {}
        statement = (
            select(TurnTraceRow)
            .where(tuple_(TurnTraceRow.conversation_id, TurnTraceRow.turn_index).in_(turns))
            .order_by(TurnTraceRow.started_at)
        )
        runs: dict[Turn, TurnRunFacts] = {}
        for row in (await self._session.execute(statement)).scalars().all():
            if row.conversation_id is None or row.turn_index is None:
                continue
            runs[(row.conversation_id, row.turn_index)] = TurnRunFacts(
                turn_id=row.turn_id,
                outcome=row.outcome,
                stop_reason=row.stop_reason,
                trace=row.trace,
            )
        return runs

    async def tool_steps(self, turn_ids: Sequence[str]) -> dict[str, list[ToolStep]]:
        """
        턴마다 한 도구 호출을 한 순서대로 읽습니다.

        @param turn_ids: 턴 번호들
        @returns: 턴 번호로 찾는 표. 도구를 쓰지 않은 턴은 들어 있지 않습니다.
        """
        if not turn_ids:
            return {}
        statement = (
            select(
                ToolExecutionRow.turn_id,
                ToolExecutionRow.title,
                ToolExecutionRow.outcome,
                ToolExecutionRow.result_summary,
            )
            .where(ToolExecutionRow.turn_id.in_(turn_ids))
            .order_by(ToolExecutionRow.created_at, ToolExecutionRow.id)
        )
        steps: dict[str, list[ToolStep]] = {}
        for turn_id, title, outcome, result_summary in (
            await self._session.execute(statement)
        ).all():
            if turn_id is None:
                continue
            steps.setdefault(turn_id, []).append(
                ToolStep(title=title, outcome=outcome, result_summary=result_summary)
            )
        return steps
