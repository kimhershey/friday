"""
@file base.py
@description DB(CMN-DB-02) — 모든 테이블 정의가 물려받는 기반 클래스입니다.
@module shared.db.base
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# 제약 조건 이름을 일정하게 만들어 변경 이력(Alembic)이 이름으로 찾을 수 있게 합니다.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """테이블 정의의 기반 클래스."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
