"""
@file yield_settings_service.py
@description service 계층 — 설정 창의 운영 모드 탭이 바꾸는 값(GPU를 양보하는 방식, 양보할 프로그램)을 맡습니다(NF-03).
@module backend.app.services.yield_settings_service

값은 settings 테이블에 둡니다. 프로그램이 켜져 있는지 살펴 운영 모드를 바꾸는 일은 작업 실행기의
GPU 관리자가 하고(규칙 5), 여기서는 규칙을 받아 적기만 합니다.
"""

import logging

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.yield_settings import (
    YieldCandidatesView,
    YieldSettingsBody,
    YieldSettingsView,
)
from backend.app.services.host_control_service import HostControlError, HostControlService
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.yield_policy import (
    MAX_YIELD_PROGRAMS,
    YIELD_POLICY_SETTING_KEY,
    YieldMethod,
    YieldPolicy,
    normalize_program_name,
    parse_yield_policy,
    program_key,
    unique_programs,
)
from shared.protocol.host_control import (
    COMMAND_SYSTEM_STATUS,
    SystemStatusArguments,
    SystemStatusData,
)

logger = logging.getLogger(__name__)

# 고를 만한 프로그램으로 호스트 에이전트에 묻는 수와 기다리는 시간(초).
_CANDIDATE_LIMIT = 20
_CANDIDATE_TIMEOUT_SECONDS = 5.0


def _invalid(detail: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "yield_invalid_setting", detail)


def _view(policy: YieldPolicy) -> YieldSettingsView:
    return YieldSettingsView(
        method=policy.method,
        methods=tuple(YieldMethod),
        programs=policy.programs,
        max_programs=MAX_YIELD_PROGRAMS,
    )


def _check_programs(texts: tuple[str, ...]) -> tuple[str, ...]:
    """적은 이름을 다듬습니다. 이름으로 쓸 수 없는 것이 있으면 받지 않고, 겹친 것은 하나만 둡니다."""
    names: list[str] = []
    for text in texts:
        name = normalize_program_name(text)
        if name is None:
            raise _invalid("프로그램은 실행 파일의 이름으로 적습니다(예: game.exe).")
        names.append(name)
    return unique_programs(names)


class YieldSettingsService:
    """GPU를 양보하는 규칙을 맡는 서비스."""

    def __init__(self, *, session_factory: SessionFactory, control: HostControlService) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param control: 켜져 있는 프로그램을 물을 호스트 에이전트
        """
        self._session_factory = session_factory
        self._control = control

    async def get_settings(self) -> YieldSettingsView:
        """양보하는 규칙을 읽습니다."""
        return _view(await self._read())

    async def update_settings(self, body: YieldSettingsBody) -> YieldSettingsView:
        """
        양보하는 규칙에서 적은 항목만 바꿉니다. 틀린 값이 하나라도 있으면 아무것도 바꾸지 않습니다.

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 규칙
        @raises ApiError 프로그램의 이름으로 쓸 수 없는 글이 있을 때(422)
        """
        # 확인: 저장하기 전에 모든 값을 봅니다.
        programs = None if body.programs is None else _check_programs(body.programs)

        # 저장: 적지 않은 항목은 앞서의 값을 둡니다.
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            current = parse_yield_policy(await repository.get(YIELD_POLICY_SETTING_KEY))
            policy = YieldPolicy(
                method=body.method if body.method is not None else current.method,
                programs=programs if programs is not None else current.programs,
            )
            await repository.set(YIELD_POLICY_SETTING_KEY, policy.to_setting())

        logger.info(
            "양보하는 규칙을 바꿨습니다 (method=%s, programs=%d개)",
            policy.method.value,
            len(policy.programs),
        )
        return _view(policy)

    async def list_candidates(self) -> YieldCandidatesView:
        """
        양보할 프로그램으로 고를 만한 것을 알려 줍니다. 지금 켜져 있고 메모리를 많이 쓰는 프로그램입니다.

        호스트 에이전트가 없거나 답하지 못하면 빈 목록입니다. 그때는 이름을 직접 적습니다.

        @returns: 이미 목록에 있는 것은 뺀 실행 파일의 이름들
        """
        if not self._control.is_available:
            return YieldCandidatesView(programs=())
        try:
            system = await self._control.run(
                COMMAND_SYSTEM_STATUS,
                SystemStatusArguments(process_limit=_CANDIDATE_LIMIT),
                SystemStatusData,
                timeout_seconds=_CANDIDATE_TIMEOUT_SECONDS,
            )
        except HostControlError:
            logger.info("켜져 있는 프로그램을 호스트 에이전트에 묻지 못했습니다")
            return YieldCandidatesView(programs=())

        # 이름으로 쓸 수 있고 아직 목록에 없는 것만 남깁니다.
        listed = {program_key(program) for program in (await self._read()).programs}
        names: list[str] = []
        for usage in system.top_by_memory:
            name = normalize_program_name(usage.name)
            if name is not None and program_key(name) not in listed:
                names.append(name)
        return YieldCandidatesView(programs=unique_programs(names))

    async def _read(self) -> YieldPolicy:
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(YIELD_POLICY_SETTING_KEY)
        return parse_yield_policy(stored)
