"""
@file health.py
@description API 명세 — 상태 점검 응답의 모양입니다.
@module backend.app.schemas.health
"""

from enum import StrEnum

from pydantic import BaseModel


class ComponentState(StrEnum):
    """구성 요소 하나의 상태."""

    OK = "ok"
    DOWN = "down"


class InternetState(StrEnum):
    """인터넷 연결의 상태. unknown은 아직 알아보지 못한 것입니다."""

    ONLINE = "online"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


class LivenessResponse(BaseModel):
    """프로세스가 떠 있는지만 알리는 응답. 프로세스 감시(SCH-WATCH)가 씁니다."""

    status: ComponentState


class ReadinessResponse(BaseModel):
    """
    백엔드가 요청을 처리할 준비가 됐는지 알리는 응답.

    @param status: 전체 상태. 구성 요소가 하나라도 내려가 있으면 down
    @param database: PostgreSQL 접속 상태
    @param host_agent: 호스트 에이전트의 연결 상태
    @param internet: 인터넷 연결의 상태. 전체 상태에는 넣지 않습니다(끊겨도 검색 외 기능은 됩니다).
    """

    status: ComponentState
    database: ComponentState
    host_agent: ComponentState
    internet: InternetState
