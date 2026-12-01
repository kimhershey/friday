"""
@file approvals.py
@description 승인(SVC-APRV) — 승인 요청 API와 상태 스트림이 쓰는 요청과 응답 모양입니다.
@module backend.app.schemas.approvals

화면의 승인 판(HD-05)과 승인과 권한 창(FW-03)이 쓰는 값입니다. 등급과 상태는 부호로만 보내고,
화면에 보일 문구는 웹이 고릅니다. 이름, 대상, 영향은 도구가 만든 글이라 그대로 보입니다.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from shared.domain.tools import ApprovalStatus, DecisionChannel, RequestChannel

# 상태 스트림(IF-14)으로 보내는 사건의 이름. 기다리는 승인 요청의 목록이 바뀔 때마다 보냅니다.
EVENT_APPROVALS = "approvals"


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ApprovalView(_Schema):
    """
    승인 요청 하나.

    @param title: 무엇을 하려는지 한 줄
    @param target: 대상
    @param impact: 수행하면 생기는 영향
    @param detail: 그대로 보여 줄 내용(셸 명령 등)
    @param grade: 판정한 등급(2 또는 3)
    @param grade_reason: 기본 등급에서 올렸으면 그 까닭
    @param request_channel: 요청한 길
    @param request_text: 사용자가 한 말
    @param decided_via: 승인이나 거부를 받은 길
    @param expires_at: 이 시각까지 대답이 없으면 취소합니다.
    """

    id: uuid.UUID
    tool_name: str
    title: str
    target: str | None
    impact: str | None
    detail: str | None
    grade: int
    grade_reason: str | None
    request_channel: RequestChannel
    request_text: str | None
    status: ApprovalStatus
    decided_via: DecisionChannel | None
    created_at: datetime
    expires_at: datetime
    resolved_at: datetime | None


class ApprovalList(_Schema):
    """승인 요청의 목록."""

    items: list[ApprovalView]


class PendingApprovals(_Schema):
    """
    지금 대답을 기다리는 승인 요청들. 상태 스트림으로 보냅니다.

    @param items: 먼저 요청한 것부터
    @param server_time: 보내는 때의 서버 시각. 화면이 남은 시간을 셀 때 시계 차이를 맞춥니다.
    """

    items: list[ApprovalView]
    server_time: datetime


class ApprovalDecisionBody(_Schema):
    """
    화면에서 내린 결정.

    @param decision: 승인(approve) 또는 거부(deny)
    """

    decision: Literal["approve", "deny"]
