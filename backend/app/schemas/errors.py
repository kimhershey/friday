"""
@file errors.py
@description API 명세 — 오류 응답의 모양입니다.
@module backend.app.schemas.errors
"""

from pydantic import BaseModel


class ErrorBody(BaseModel):
    """
    오류 내용.

    @param code: 웹이 문구를 고를 때 쓰는 오류 코드
    @param detail: 개발자용 설명
    @param data: 문구에 끼워 넣을 값(예: 예산을 넘은 양). 없으면 None
    """

    code: str
    detail: str
    data: dict[str, int | str] | None = None


class ErrorResponse(BaseModel):
    """모든 오류 응답의 겉모양."""

    error: ErrorBody
