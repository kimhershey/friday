"""
@file tools.py
@description 도구 등록부(SVC-TOOL-01) — 도구 목록 API의 응답 모양입니다. 읽기만 있습니다.
@module backend.app.schemas.tools

화면의 도구 창(FW-06)이 쓰는 값입니다. 모델에 알려 주는 설명과 인자 스키마는 넣지 않습니다.
"""

from pydantic import BaseModel, ConfigDict

from shared.domain.tools import PermissionGrade, ToolGroup


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ToolView(_Schema):
    """
    등록된 도구 하나.

    @param name: 모델이 부르는 이름
    @param title: 화면과 활동 기록에 보이는 이름
    @param group: 도구의 묶음
    @param base_grade: 기본 등급. 인자에 따라 올라갈 수만 있습니다.
    """

    name: str
    title: str
    group: ToolGroup
    base_grade: PermissionGrade


class ToolList(_Schema):
    """
    @param items: 등록된 도구(등록한 순서대로)
    """

    items: list[ToolView]
