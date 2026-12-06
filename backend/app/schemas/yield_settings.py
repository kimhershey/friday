"""
@file yield_settings.py
@description schema — 설정 창의 운영 모드 탭이 바꾸는 값(GPU를 양보하는 방식, 양보할 프로그램)의 요청과 응답 모양입니다(NF-03).
@module backend.app.schemas.yield_settings
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.yield_policy import MAX_YIELD_PROGRAMS, YieldMethod

# 이름 하나의 길이 한도. 경로째로 적어도 받아 끝의 이름만 남기도록 넉넉히 받습니다.
_MAX_PROGRAM_TEXT = 400


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class YieldSettingsView(_Schema):
    """
    GPU를 양보하는 규칙.

    @param method: 양보하는 방식
    @param methods: 고를 수 있는 방식
    @param programs: 양보할 프로그램의 실행 파일 이름. 하나라도 켜져 있으면 양보합니다.
    @param max_programs: 적을 수 있는 프로그램의 수
    """

    method: YieldMethod
    methods: tuple[YieldMethod, ...]
    programs: tuple[str, ...]
    max_programs: int


class YieldSettingsBody(_Schema):
    """
    GPU를 양보하는 규칙을 바꾸는 요청. 적은 항목만 바꿉니다.

    @param method: 양보하는 방식
    @param programs: 양보할 프로그램의 전체 목록(실행 파일의 이름이나 경로)
    """

    method: YieldMethod | None = None
    programs: (
        Annotated[
            tuple[Annotated[str, Field(min_length=1, max_length=_MAX_PROGRAM_TEXT)], ...],
            Field(max_length=MAX_YIELD_PROGRAMS),
        ]
        | None
    ) = None


class YieldCandidatesView(_Schema):
    """
    양보할 프로그램으로 고를 만한 것.

    @param programs: 지금 켜져 있고 메모리를 많이 쓰는 프로그램의 실행 파일 이름(많은 순서). 호스트 에이전트에 묻지 못했으면 빈 목록
    """

    programs: tuple[str, ...]
