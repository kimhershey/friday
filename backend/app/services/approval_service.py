"""
@file approval_service.py
@description service 계층(SVC-APRV-01) — 2·3등급 동작을 수행하기 전에 사용자에게 묻고 대답을 기다립니다.
@module backend.app.services.approval_service

승인 요청은 DB에 남기고, 대답을 기다리는 요청의 목록은 상태 스트림(IF-14)으로 화면에 알립니다.
기다리는 시간 안에 대답이 없으면 취소합니다. 대답 없이 수행하는 길은 없습니다.
기다리는 요청은 이 프로세스의 메모리에 있으므로, 백엔드가 다시 뜨면 남아 있던 요청은 취소로 닫습니다.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.errors import ApiError
from backend.app.repositories.approval_repository import ApprovalRepository
from backend.app.schemas.approvals import (
    EVENT_APPROVALS,
    ApprovalList,
    ApprovalView,
    PendingApprovals,
)
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_session_service import VoiceSessionService
from backend.app.tools.base import ActionSummary
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.tools import ApprovalRow
from shared.domain.tools import (
    ApprovalStatus,
    DecisionChannel,
    PermissionGrade,
    RequestChannel,
)
from shared.domain.voice import VoiceActivity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ApprovalDraft:
    """
    승인을 물을 동작.

    @param turn_id: 요청한 턴의 번호
    @param conversation_id: 요청한 대화의 번호
    @param tool_name: 도구 이름
    @param summary: 사람이 읽는 동작의 요약
    @param grade: 판정한 등급
    @param grade_reason: 기본 등급에서 올렸으면 그 까닭
    @param channel: 요청한 길
    @param request_text: 사용자가 한 말
    """

    turn_id: str
    conversation_id: uuid.UUID | None
    tool_name: str
    summary: ActionSummary
    grade: PermissionGrade
    grade_reason: str | None
    channel: RequestChannel
    request_text: str | None


@dataclass(frozen=True)
class ApprovalResult:
    """
    승인 요청의 끝.

    @param approval_id: 요청의 번호
    @param status: 끝난 상태
    @param decided_via: 승인이나 거부를 받은 길. 시간 초과와 취소는 None
    """

    approval_id: uuid.UUID
    status: ApprovalStatus
    decided_via: DecisionChannel | None

    @property
    def is_approved(self) -> bool:
        """사용자가 승인했는지."""
        return self.status is ApprovalStatus.APPROVED


@dataclass
class _Waiter:
    """대답을 기다리는 요청 하나."""

    view: ApprovalView
    # 대답이 오면 켜집니다.
    answered: asyncio.Event
    # 이 요청을 열 때 정한, 대답을 기다리는 시간(초). 그 뒤에 설정이 바뀌어도 그대로입니다.
    wait_seconds: float
    # 받은 대답. 아직 없으면 None
    result: ApprovalResult | None = None


def _view(row: ApprovalRow) -> ApprovalView:
    """DB의 요청을 API 모양으로 바꿉니다."""
    return ApprovalView(
        id=row.id,
        tool_name=row.tool_name,
        title=row.title,
        target=row.target,
        impact=row.impact,
        detail=row.detail,
        grade=row.grade,
        grade_reason=row.grade_reason,
        request_channel=RequestChannel(row.request_channel),
        request_text=row.request_text,
        status=ApprovalStatus(row.status),
        decided_via=DecisionChannel(row.decided_via) if row.decided_via is not None else None,
        created_at=row.created_at,
        expires_at=row.expires_at,
        resolved_at=row.resolved_at,
    )


class ApprovalService:
    """
    승인 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param stream: 기다리는 요청의 목록을 화면으로 넘기는 상태 전달 서비스
    @param wait_seconds: 대답을 기다리는 시간(초)
    @param voice: 음성 세션. 넘기면 기다리는 동안 화면의 마크에 승인 대기로 보입니다.
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        stream: StatusStreamService,
        wait_seconds: float,
        voice: VoiceSessionService | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._stream = stream
        self._wait_seconds = wait_seconds
        self._voice = voice
        self._now = now
        # 대답을 기다리는 요청들. 먼저 요청한 것부터 들어 있습니다.
        self._waiting: dict[uuid.UUID, _Waiter] = {}
        self._publish()

    @property
    def wait_seconds(self) -> float:
        """새로 여는 요청이 대답을 기다리는 시간(초)."""
        return self._wait_seconds

    def set_wait_seconds(self, seconds: float) -> None:
        """
        대답을 기다리는 시간을 바꿉니다. 이미 기다리고 있는 요청은 열 때 정한 시간을 그대로 씁니다.

        @param seconds: 새로 여는 요청부터 쓸 시간(초)
        """
        self._wait_seconds = seconds

    @property
    def pending(self) -> tuple[ApprovalView, ...]:
        """지금 대답을 기다리는 요청들(먼저 요청한 것부터)."""
        return tuple(waiter.view for waiter in self._waiting.values())

    def _publish(self) -> None:
        """기다리는 요청의 목록을 화면에 알립니다."""
        snapshot = PendingApprovals(items=list(self.pending), server_time=self._now())
        self._stream.publish(EVENT_APPROVALS, snapshot, keep=True)

    def _awaiting_approval(self) -> AbstractContextManager[None]:
        """음성 세션에 승인을 기다리는 중임을 알리는 구간을 만듭니다."""
        if self._voice is None:
            return nullcontext()
        return self._voice.activity(VoiceActivity.APPROVAL)

    async def _close_row(self, result: ApprovalResult) -> None:
        """요청을 끝난 상태로 DB에 남깁니다."""
        async with session_scope(self._session_factory) as session:
            await ApprovalRepository(session).resolve(
                result.approval_id,
                status=result.status,
                decided_via=result.decided_via,
                resolved_at=self._now(),
            )

    async def _give_up(self, waiter: _Waiter, status_: ApprovalStatus) -> ApprovalResult:
        """대답 없이 끝난 요청(시간 초과, 취소)을 닫습니다."""
        self._waiting.pop(waiter.view.id, None)
        result = ApprovalResult(approval_id=waiter.view.id, status=status_, decided_via=None)
        waiter.result = result
        self._publish()
        await self._close_row(result)
        return result

    async def open(self, draft: ApprovalDraft) -> ApprovalView:
        """
        승인 요청을 남기고 화면에 알립니다. 대답은 `wait`로 기다립니다.

        @param draft: 승인을 물을 동작
        @returns: 대답을 기다리는 요청
        """
        created_at = self._now()
        wait_seconds = self._wait_seconds
        row = ApprovalRow(
            turn_id=draft.turn_id,
            conversation_id=draft.conversation_id,
            tool_name=draft.tool_name,
            title=draft.summary.title,
            target=draft.summary.target,
            impact=draft.summary.impact,
            detail=draft.summary.detail,
            grade=int(draft.grade),
            grade_reason=draft.grade_reason,
            request_channel=draft.channel.value,
            request_text=draft.request_text,
            status=ApprovalStatus.PENDING.value,
            created_at=created_at,
            expires_at=created_at + timedelta(seconds=wait_seconds),
        )
        async with session_scope(self._session_factory) as session:
            view = _view(await ApprovalRepository(session).add(row))
        self._waiting[view.id] = _Waiter(
            view=view, answered=asyncio.Event(), wait_seconds=wait_seconds
        )
        self._publish()
        return view

    async def wait(self, approval_id: uuid.UUID) -> ApprovalResult:
        """
        연 요청의 대답을 기다립니다. 기다리는 동안 화면의 마크에는 승인 대기로 보입니다.

        @param approval_id: `open`이 내준 요청의 번호
        @returns: 승인, 거부, 시간 초과, 취소 가운데 하나
        @raises asyncio.CancelledError: 기다리는 중에 턴이 멈췄을 때. 요청은 취소로 닫습니다.
        """
        waiter = self._waiting.get(approval_id)
        if waiter is None:
            # 기다리지 않는 요청은 승인으로 보지 않습니다.
            return ApprovalResult(
                approval_id=approval_id, status=ApprovalStatus.CANCELLED, decided_via=None
            )

        try:
            with self._awaiting_approval():
                async with asyncio.timeout(waiter.wait_seconds):
                    await waiter.answered.wait()
        except TimeoutError:
            # 시간이 다 된 바로 그때 대답이 왔으면 대답을 따릅니다.
            if waiter.result is None:
                return await self._give_up(waiter, ApprovalStatus.TIMED_OUT)
        except asyncio.CancelledError:
            # 턴이 멈췄습니다. 대답을 받기 전이었으면 요청을 취소로 닫습니다.
            if waiter.result is None:
                await asyncio.shield(self._give_up(waiter, ApprovalStatus.CANCELLED))
            raise

        result = waiter.result
        if result is None:
            # 깨어났는데 대답이 없는 일은 없어야 합니다. 그래도 승인으로 보지는 않습니다.
            return await self._give_up(waiter, ApprovalStatus.CANCELLED)
        return result

    async def cancel(self, approval_id: uuid.UUID) -> None:
        """
        아직 대답을 받지 못한 요청을 취소로 닫습니다. 이미 끝난 요청이면 아무 일도 하지 않습니다.

        연 뒤 기다리기 전에 턴이 멈췄을 때 부릅니다.

        @param approval_id: 요청의 번호
        """
        waiter = self._waiting.get(approval_id)
        if waiter is not None and waiter.result is None:
            await self._give_up(waiter, ApprovalStatus.CANCELLED)

    async def request(self, draft: ApprovalDraft) -> ApprovalResult:
        """
        사용자에게 승인을 묻고 대답을 기다립니다. `open`과 `wait`를 이어서 부릅니다.

        @param draft: 승인을 물을 동작
        @returns: 승인, 거부, 시간 초과, 취소 가운데 하나
        """
        view = await self.open(draft)
        return await self.wait(view.id)

    async def decide(
        self, approval_id: uuid.UUID, *, is_approved: bool, via: DecisionChannel
    ) -> ApprovalView:
        """
        기다리는 요청에 승인이나 거부로 답합니다.

        @param approval_id: 요청의 번호
        @param is_approved: 승인이면 True, 거부면 False
        @param via: 대답을 받은 길
        @returns: 끝난 요청
        @raises ApiError 없는 요청일 때(404), 이미 끝난 요청일 때(409)
        """
        # 기다리는 요청을 먼저 꺼내 두 번 답하지 못하게 합니다.
        waiter = self._waiting.pop(approval_id, None)
        if waiter is None:
            raise await self._not_waiting(approval_id)

        status_ = ApprovalStatus.APPROVED if is_approved else ApprovalStatus.DENIED
        result = ApprovalResult(approval_id=approval_id, status=status_, decided_via=via)
        waiter.result = result
        self._publish()

        # 대답을 DB에 남긴 뒤에 기다리던 쪽을 깨웁니다.
        try:
            await self._close_row(result)
        finally:
            waiter.answered.set()
        return waiter.view.model_copy(
            update={"status": status_, "decided_via": via, "resolved_at": self._now()}
        )

    async def _not_waiting(self, approval_id: uuid.UUID) -> ApiError:
        """기다리지 않는 요청에 답하려 할 때의 오류를 고릅니다."""
        async with session_scope(self._session_factory) as session:
            row = await ApprovalRepository(session).get(approval_id)
        if row is None:
            return ApiError(status.HTTP_404_NOT_FOUND, "approval_not_found", "승인 요청이 없습니다")
        return ApiError(
            status.HTTP_409_CONFLICT, "approval_already_resolved", "이미 끝난 승인 요청입니다"
        )

    async def list_pending(self) -> ApprovalList:
        """지금 대답을 기다리는 요청을 먼저 요청한 것부터 내줍니다."""
        return ApprovalList(items=list(self.pending))

    async def list_resolved(self, *, limit: int) -> ApprovalList:
        """
        끝난 요청(지난 결정)을 새것부터 내줍니다.

        @param limit: 최대 건수
        """
        async with session_scope(self._session_factory) as session:
            rows = await ApprovalRepository(session).list_resolved(limit=limit)
            return ApprovalList(items=[_view(row) for row in rows])

    async def close_stale(self) -> None:
        """
        앞선 실행에서 기다리는 중으로 남은 요청을 취소로 닫습니다. 백엔드가 뜰 때 한 번 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다. 기다리는 요청의 목록은 메모리에서 내므로 화면에는 보이지 않습니다.
        """
        try:
            async with session_scope(self._session_factory) as session:
                count = await ApprovalRepository(session).cancel_pending(resolved_at=self._now())
        except (SQLAlchemyError, OSError):
            logger.warning("승인: 남아 있던 요청을 닫지 못했습니다(DB에 닿지 못함)")
            return
        if count:
            logger.info("승인: 앞선 실행에서 남은 요청 %d건을 취소로 닫았습니다", count)

    async def aclose(self) -> None:
        """기다리는 요청을 모두 취소로 닫습니다. 백엔드가 내려갈 때 부릅니다."""
        for waiter in list(self._waiting.values()):
            if waiter.result is None:
                await self._give_up(waiter, ApprovalStatus.CANCELLED)
            waiter.answered.set()
