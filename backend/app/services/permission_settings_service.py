"""
@file permission_settings_service.py
@description service 계층 — 설정 창의 권한 탭이 바꾸는 값(승인의 대답을 기다리는 시간, 열어도 되는 내부 주소)을 맡습니다.
@module backend.app.services.permission_settings_service

값은 settings 테이블에 두고, 바꾸면 승인 서비스와 웹 주소 문지기에 바로 입힙니다.
저장된 값이 없으면 환경변수의 값(FRIDAY_TOOLS_APPROVAL_WAIT_SECONDS)을 씁니다.
환경변수로 허용한 내부 주소(FRIDAY_BROWSER_ALLOWED_INTERNAL_HOSTS)는 화면에서 빼지 못합니다.
승인을 묻는 방식, 대답이 없을 때의 처리, 4등급 금지 목록은 바꾸는 길을 두지 않습니다.
"""

import logging
from typing import Any

from fastapi import status
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.errors import ApiError
from backend.app.schemas.permission_settings import (
    APPROVAL_WAIT_CHOICES,
    MAX_INTERNAL_HOSTS,
    PermissionSettingsBody,
    PermissionSettingsView,
)
from backend.app.services.approval_service import ApprovalService
from backend.app.services.web_address_guard import WebAddressGuard, normalize_internal_host
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository

logger = logging.getLogger(__name__)

_PREFIX = "permissions."
_WAIT_KEY = "permissions.approval_wait_seconds"
_HOSTS_KEY = "permissions.internal_hosts"


def _invalid(detail: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "permission_invalid_setting", detail)


def _read_wait(stored: Any) -> int | None:
    """저장된 값을 기다리는 시간으로 읽습니다. 고를 수 있는 값이 아니면 없는 것으로 봅니다."""
    is_choice = isinstance(stored, int) and stored in APPROVAL_WAIT_CHOICES
    return stored if is_choice else None


def _read_hosts(stored: Any) -> tuple[str, ...]:
    """저장된 값을 내부 주소의 목록으로 읽습니다. 모양이 다른 것은 버립니다."""
    if not isinstance(stored, list):
        return ()
    hosts: list[str] = []
    for item in stored[:MAX_INTERNAL_HOSTS]:
        host = normalize_internal_host(item) if isinstance(item, str) else None
        if host is not None and host not in hosts:
            hosts.append(host)
    return tuple(hosts)


class PermissionSettingsService:
    """권한 설정 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        approvals: ApprovalService,
        guard: WebAddressGuard,
        default_wait_seconds: float,
    ) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param approvals: 기다리는 시간을 입힐 승인 서비스
        @param guard: 더한 내부 주소를 입힐 웹 주소 문지기
        @param default_wait_seconds: 저장된 값이 없을 때의 기다리는 시간(초)
        """
        self._session_factory = session_factory
        self._approvals = approvals
        self._guard = guard
        self._default_wait_seconds = default_wait_seconds

    async def load(self) -> PermissionSettingsView | None:
        """
        저장된 설정을 읽어 승인 서비스와 웹 주소 문지기에 입힙니다. 백엔드가 뜰 때 한 번 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다. 그때는 환경변수의 값으로 돌고, 설정 창에서 더한 내부 주소는 열지 않습니다.

        @returns: 입힌 설정. DB에 닿지 못했으면 None
        """
        try:
            view = await self.get_settings()
        except (SQLAlchemyError, OSError):
            logger.warning(
                "권한 설정: 저장된 값을 읽지 못해 환경변수의 값으로 돕니다(DB에 닿지 못함)"
            )
            return None
        self._apply(view)
        return view

    async def get_settings(self) -> PermissionSettingsView:
        """권한 설정을 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get_by_prefix(_PREFIX)
        wait_seconds = _read_wait(stored.get(_WAIT_KEY))
        if wait_seconds is None:
            wait_seconds = round(self._default_wait_seconds)
        fixed = self._guard.fixed_hosts
        added = tuple(host for host in _read_hosts(stored.get(_HOSTS_KEY)) if host not in fixed)
        return PermissionSettingsView(
            approval_wait_seconds=wait_seconds,
            approval_wait_choices=APPROVAL_WAIT_CHOICES,
            fixed_internal_hosts=fixed,
            internal_hosts=added,
        )

    async def update_settings(self, body: PermissionSettingsBody) -> PermissionSettingsView:
        """
        권한 설정에서 적은 항목만 바꾸고 바로 입힙니다. 틀린 값이 하나라도 있으면 아무것도 바꾸지 않습니다.

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 설정
        @raises ApiError 고를 수 없는 시간이거나 주소의 모양이 아닐 때(422)
        """
        # 확인: 저장하기 전에 모든 값을 봅니다.
        wait_seconds = body.approval_wait_seconds
        if wait_seconds is not None and wait_seconds not in APPROVAL_WAIT_CHOICES:
            raise _invalid("대답을 기다리는 시간은 고를 수 있는 값 가운데 하나여야 합니다.")
        hosts = None if body.internal_hosts is None else self._check_hosts(body.internal_hosts)

        # 저장
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            if wait_seconds is not None:
                await repository.set(_WAIT_KEY, wait_seconds)
            if hosts is not None:
                await repository.set(_HOSTS_KEY, list(hosts))

        # 입히기: 새로 여는 승인 요청과 다음 웹 요청부터 씁니다.
        view = await self.get_settings()
        self._apply(view)
        logger.info(
            "권한 설정을 바꿨습니다 (approval_wait_seconds=%d, internal_hosts=%d개)",
            view.approval_wait_seconds,
            len(view.internal_hosts),
        )
        return view

    def _check_hosts(self, texts: tuple[str, ...]) -> tuple[str, ...]:
        """적은 주소를 다듬습니다. 겹친 것과 환경변수로 이미 허용한 것은 뺍니다."""
        fixed = self._guard.fixed_hosts
        hosts: list[str] = []
        for text in texts:
            host = normalize_internal_host(text)
            if host is None:
                raise _invalid(
                    "내부 주소는 호스트 이름이나 IP만 적습니다(http://, 포트, 경로는 빼고)."
                )
            if host not in hosts and host not in fixed:
                hosts.append(host)
        return tuple(hosts)

    def _apply(self, view: PermissionSettingsView) -> None:
        self._approvals.set_wait_seconds(float(view.approval_wait_seconds))
        self._guard.set_added_hosts(view.internal_hosts)
