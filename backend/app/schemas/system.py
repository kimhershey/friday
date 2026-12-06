"""
@file system.py
@description API 명세 — 시스템 판이 보이는 운영 모드, GPU 메모리, 대화 모델의 모양입니다.
@module backend.app.schemas.system
"""

from pydantic import BaseModel

from shared.domain.operating_mode import OperatingMode


class GpuMemoryView(BaseModel):
    """
    GPU 메모리의 지금 상태. 이 PC의 GPU를 통틀어 잰 값입니다.

    @param used_mb: 쓰고 있는 메모리(MB)
    @param total_mb: 전체 메모리(MB)
    """

    used_mb: int
    total_mb: int


class SystemOverviewResponse(BaseModel):
    """
    시스템 판의 윗부분에 보일 값.

    @param operating_mode: GPU 운영 모드
    @param yielding_to: GPU를 양보하고 있는 프로그램의 실행 파일 이름. 양보하고 있지 않으면 None
    @param gpu_memory: GPU 메모리. 작업 실행기가 재지 못했거나 잰 값이 낡았으면 None
    @param main_model: 대화 자리에 꽂힌 모델의 이름. 비어 있으면 None
    """

    operating_mode: OperatingMode
    yielding_to: str | None = None
    gpu_memory: GpuMemoryView | None
    main_model: str | None
