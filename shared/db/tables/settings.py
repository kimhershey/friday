"""
@file settings.py
@description DB(CMN-DB-02) — 묶음 "설정"의 테이블 정의입니다.
@module shared.db.tables.settings

로그인이 없으므로 계정 테이블은 두지 않습니다(R12).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base


class SettingRow(Base):
    """
    설정 한 건. 키는 점으로 구분한 이름(예: ui.theme), 값은 JSON입니다.

    테마, 단축키, 옮긴 창의 자리처럼 화면에서 바꾸는 값을 담습니다.
    주소, 포트, 토큰 같은 값은 여기가 아니라 환경변수에 둡니다(규칙 9).
    """

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
