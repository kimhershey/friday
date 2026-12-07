"""
@file procedures.py
@description 저장한 절차(SVC-BLT) — 저장한 절차 API의 응답 모양입니다(AG-07).
@module backend.app.schemas.procedures

화면의 작업 창(FW-04)의 "저장된 절차" 탭이 쓰는 값입니다. 절차를 만들고 고치는 일은 대화로 합니다.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ProcedureView(_Schema):
    """
    저장한 절차 하나.

    @param name: 사용자가 붙인 이름
    @param steps: 사람의 말로 적은 단계(차례대로)
    @param run_count: 실행한 횟수
    @param last_run_at: 마지막으로 실행한 시각. 실행한 적이 없으면 None
    """

    id: uuid.UUID
    name: str
    steps: list[str]
    run_count: int
    last_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ProcedureList(_Schema):
    """
    저장한 절차의 목록.

    @param items: 절차(이름의 차례로)
    @param limit: 저장해 둘 수 있는 절차의 수
    """

    items: list[ProcedureView]
    limit: int
