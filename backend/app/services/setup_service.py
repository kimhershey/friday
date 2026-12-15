"""
@file setup_service.py
@description service 계층 — 첫 설정 화면(UI-18)에 보일 이 PC의 점검과 모델의 상태를 모으고, 첫 설정을 마쳤음을 적습니다.
@module backend.app.services.setup_service

점검은 저마다 맡은 쪽에 묻습니다(규칙 7). 운영체제는 호스트 에이전트의 자기소개에서, GPU 메모리는 작업 실행기가
재서 적어 둔 값에서, 디스크는 Data Storage에서, Chrome과 음성 서버는 어댑터에서 읽습니다.
알아볼 수 없는 것은 맞다고도 틀리다고도 하지 않고 모른다고 답합니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from backend.app.ports.setup_probes import ChromeLocator, SpeechServerKind, SpeechServerProbe
from backend.app.schemas.setup import (
    ChatModelView,
    CheckState,
    DiskCheck,
    GpuCheck,
    OsCheck,
    PcChecks,
    SetupCompletionResponse,
    SetupModels,
    SetupStatusResponse,
    SpeechModelState,
    SpeechModelView,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.slot_service import SlotService
from backend.app.services.system_overview_service import MAIN_MODEL_SLOT, SystemOverviewService
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.models import ModelRow
from shared.domain.models import ModelStatus
from shared.domain.operating_mode import OperatingMode
from shared.ports.data_storage import SpaceReportingStorage
from shared.protocol.host_link import HostHello
from shared.protocol.speech_link import SpeechEngineState

logger = logging.getLogger(__name__)

# 첫 설정을 마친 시각을 적어 두는 settings 테이블의 키. 값은 ISO 8601 글입니다.
SETUP_COMPLETED_SETTING_KEY = "setup.completed_at"

_WINDOWS_PLATFORM = "win32"
# Windows 11은 판 번호의 셋째 자리(빌드)가 22000부터입니다. Windows 10과 앞의 두 자리(10.0)가 같습니다.
_WINDOWS_11_FIRST_BUILD = 22000
_BUILD_PART_INDEX = 2

_SPEECH_STATES = {
    SpeechEngineState.READY: SpeechModelState.READY,
    SpeechEngineState.LOADING: SpeechModelState.LOADING,
    SpeechEngineState.FAILED: SpeechModelState.FAILED,
}


@dataclass(frozen=True)
class SpeechModelNames:
    """
    화면에 보일 음성 모델의 이름. 환경변수의 설정에서 읽은 값입니다.

    @param stt: 음성 인식 모델의 이름
    @param tts: 음성 합성 모델의 이름
    @param tts_is_configured: 음성 합성 서버를 띄울 설정을 적었는지
    """

    stt: str
    tts: str
    tts_is_configured: bool


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _windows_build(version: str) -> int | None:
    """판 번호(예: 10.0.22631)에서 빌드 번호를 읽습니다. 모양이 다르면 None."""
    parts = version.split(".")
    if len(parts) <= _BUILD_PART_INDEX or not parts[_BUILD_PART_INDEX].isdigit():
        return None
    return int(parts[_BUILD_PART_INDEX])


def check_os(hello: HostHello | None) -> OsCheck:
    """
    호스트 에이전트의 자기소개로 운영체제가 Windows 11인지 봅니다.

    @param hello: 붙어 있는 호스트 에이전트의 자기소개. 붙어 있지 않으면 None
    @returns: 점검 결과
    """
    if hello is None:
        return OsCheck(state=CheckState.UNKNOWN, platform=None, version=None)

    version = hello.os_version or None
    if hello.platform != _WINDOWS_PLATFORM:
        return OsCheck(state=CheckState.PROBLEM, platform=hello.platform, version=version)

    # 판 번호를 알리지 않는 옛 에이전트이거나 모양이 다르면 10인지 11인지 가릴 수 없습니다.
    build = _windows_build(hello.os_version)
    if build is None:
        return OsCheck(state=CheckState.UNKNOWN, platform=hello.platform, version=version)

    state = CheckState.OK if build >= _WINDOWS_11_FIRST_BUILD else CheckState.PROBLEM
    return OsCheck(state=state, platform=hello.platform, version=version)


def _parse_completed_at(value: object) -> datetime | None:
    """저장된 값에서 마친 시각을 읽습니다. 없거나 모양이 다르면 None."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _chat_model_view(row: ModelRow | None) -> ChatModelView | None:
    if row is None:
        return None
    return ChatModelView(
        name=row.name,
        quantization=row.quantization,
        size_bytes=row.size_bytes,
        status=ModelStatus(row.status),
    )


class SetupService:
    """
    첫 설정 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param host: 호스트 에이전트 연결. 자기소개에서 운영체제를 읽습니다.
    @param slots: 자리 서비스. 일반 모드의 예산과 쓰는 메모리를 읽습니다.
    @param overview: 시스템 개요 서비스. 작업 실행기가 잰 GPU 메모리를 읽습니다.
    @param space: 남은 공간을 알려 주는 저장소. 알려 주지 못하는 저장소이면 None
    @param chrome: Chrome이 있는지 알아보는 어댑터
    @param speech: 음성 서버의 상태를 묻는 어댑터
    @param speech_names: 화면에 보일 음성 모델의 이름
    @param now: 지금 시각을 내주는 함수(테스트에서 바꿉니다)
    @param on_completed: 첫 설정을 처음 마쳤을 때 부르는 함수(호출 연습 끄기). 없으면 None
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        host: HostConnectionService,
        slots: SlotService,
        overview: SystemOverviewService,
        space: SpaceReportingStorage | None,
        chrome: ChromeLocator,
        speech: SpeechServerProbe,
        speech_names: SpeechModelNames,
        now: Callable[[], datetime] = _utc_now,
        on_completed: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._host = host
        self._slots = slots
        self._overview = overview
        self._space = space
        self._chrome = chrome
        self._speech = speech
        self._speech_names = speech_names
        self._now = now
        self._on_completed = on_completed

    async def read(self) -> SetupStatusResponse:
        """
        첫 설정을 마쳤는지와 이 PC의 점검, 모델의 상태를 읽습니다.

        @returns: 첫 설정의 상태
        """
        # 1) DB에서 읽는 것: 마친 시각, 대화 자리의 모델, 일반 모드의 예산.
        async with session_scope(self._session_factory) as session:
            completed_value = await SettingsRepository(session).get(SETUP_COMPLETED_SETTING_KEY)
            assignment = await ModelsRepository(session).get_slot(
                OperatingMode.NORMAL, MAIN_MODEL_SLOT
            )
            chat = _chat_model_view(assignment.model)
        board = await self._slots.get_board(OperatingMode.NORMAL)
        gpu_memory = await self._overview.read_gpu_memory()

        # 2) 바깥에 묻는 것은 함께 묻습니다. 하나가 느려도 나머지를 붙잡지 않습니다.
        free_bytes, has_chrome, stt_state, tts_state = await asyncio.gather(
            self._read_free_bytes(),
            self._chrome.is_installed(),
            self._speech.read_state(SpeechServerKind.STT),
            self._read_tts_state(),
        )

        pc = PcChecks(
            os=check_os(self._host.hello),
            gpu=GpuCheck(
                total_mb=gpu_memory.total_mb if gpu_memory is not None else None,
                budget_mb=board.budget_mb,
            ),
            disk=DiskCheck(free_bytes=free_bytes),
            chrome=CheckState.OK if has_chrome else CheckState.PROBLEM,
        )
        models = SetupModels(
            chat=chat,
            stt=SpeechModelView(name=self._speech_names.stt, state=_speech_view_state(stt_state)),
            tts=SpeechModelView(name=self._speech_names.tts, state=tts_state),
            used_mb=board.used_mb,
            budget_mb=board.budget_mb,
        )
        return SetupStatusResponse(
            completed_at=_parse_completed_at(completed_value), pc=pc, models=models
        )

    async def read_completion(self) -> SetupCompletionResponse:
        """
        첫 설정을 마쳤는지만 읽습니다. DB만 보고 바깥(음성 서버, Chrome, 저장소)에는 묻지 않아,
        음성 서버가 떠 있지 않아 점검이 늦을 때에도 곧바로 답합니다.

        @returns: 첫 설정을 마친 시각
        """
        async with session_scope(self._session_factory) as session:
            completed_value = await SettingsRepository(session).get(SETUP_COMPLETED_SETTING_KEY)
        return SetupCompletionResponse(completed_at=_parse_completed_at(completed_value))

    async def complete(self) -> SetupStatusResponse:
        """
        첫 설정을 마쳤다고 적습니다. 이미 마쳤으면 처음 마친 시각을 그대로 둡니다.

        @returns: 적은 뒤의 상태
        """
        # 1) 처음 마친 때만 시각을 적습니다.
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            existing = _parse_completed_at(await settings.get(SETUP_COMPLETED_SETTING_KEY))
            is_first_completion = existing is None
            if is_first_completion:
                await settings.set(SETUP_COMPLETED_SETTING_KEY, self._now().isoformat())

        # 2) 처음 마쳤으면 알립니다(호출 연습을 끕니다).
        if is_first_completion and self._on_completed is not None:
            await self._on_completed()
        return await self.read()

    async def _read_free_bytes(self) -> int | None:
        """저장소의 남은 공간을 읽습니다. 읽지 못하면 None."""
        if self._space is None:
            return None
        try:
            return await self._space.free_bytes()
        except OSError:
            logger.warning("저장소의 남은 공간을 읽지 못했습니다", exc_info=True)
            return None

    async def _read_tts_state(self) -> SpeechModelState:
        """음성 합성 서버의 상태를 읽습니다. 설정을 적지 않았으면 서버에 묻지 않습니다."""
        if not self._speech_names.tts_is_configured:
            return SpeechModelState.NOT_CONFIGURED
        return _speech_view_state(await self._speech.read_state(SpeechServerKind.TTS))


def _speech_view_state(state: SpeechEngineState | None) -> SpeechModelState:
    """서버가 알린 상태를 화면에 보일 상태로 바꿉니다. 닿지 못했으면 떠 있지 않은 것으로 봅니다."""
    if state is None:
        return SpeechModelState.STOPPED
    return _SPEECH_STATES[state]
