"""
@file voice_session_service.py
@description service 계층(SVC-VOICE-01) — 음성 세션의 상태(듣는 중, 생각하는 중, 말하는 중 등)를 맡습니다.
@module backend.app.services.voice_session_service

호스트 에이전트가 알리는 듣기 상태와, 백엔드의 다른 서비스가 알리는 프라이데이의 일을 합쳐
화면에 알릴 상태를 정하고 상태 전달 서비스에 넘깁니다. 소리 크기 측정값은 지금 상태에서
막대를 움직이는 소리일 때만 화면으로 넘깁니다(UI-09).
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from backend.app.schemas.voice_status import (
    EVENT_LEVEL,
    EVENT_VOICE,
    LevelSample,
    VoiceStatus,
    WorkStatus,
)
from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from backend.app.services.status_stream_service import StatusStreamService
from shared.domain.voice import (
    ListeningState,
    VoiceActivity,
    VoiceState,
    level_source_for,
    resolve_voice_state,
)
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    KIND_AUDIO_LEVELS,
    KIND_VOICE_LISTENING,
    AudioLevels,
    VoiceListening,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Activity:
    """
    프라이데이가 하고 있는 일 하나.

    @param kind: 일의 종류
    @param work: 수행하는 일의 이름과 시작한 시각. 이름을 넘기지 않았으면 None
    """

    kind: VoiceActivity
    work: WorkStatus | None = None


class VoiceSessionService:
    """음성 세션 서비스. 호스트 에이전트가 하나뿐이므로 세션도 하나입니다."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        stream: StatusStreamService,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """
        @param host: 호스트 에이전트 연결. 듣기 상태와 측정값 메시지의 처리기를 여기에 등록합니다.
        @param stream: 상태를 화면으로 넘기는 상태 전달 서비스
        @param now: 지금 시각(UTC)을 주는 함수. 수행을 시작한 시각을 적습니다.
        """
        self._stream = stream
        self._now = now
        # 호스트 에이전트가 알린 듣기 상태. 연결이 없거나 아직 알리지 않았으면 None입니다.
        self._listening: ListeningState | None = None
        self._follow_up_seconds: float | None = None
        # 호스트 에이전트가 호출어를 가릴 준비가 됐는지. 알리지 않는 옛 에이전트는 준비된 것으로 봅니다.
        self._wake_ready = True
        # 지금 하고 있는 일들. 가장 늦게 시작한 일을 화면에 보입니다.
        self._activities: dict[int, _Activity] = {}
        self._next_activity_id = 0
        self._status = self._resolve()
        # 상태가 바뀔 때마다 불릴 함수들. 호스트 에이전트에 알리는 서비스가 등록합니다.
        self._listeners: list[Callable[[VoiceStatus], None]] = []

        host.router.register(KIND_VOICE_LISTENING, VoiceListening, self._on_listening)
        host.router.register(KIND_AUDIO_LEVELS, AudioLevels, self._on_levels)
        host.add_connection_listener(self._on_connection_changed)
        self._stream.publish(EVENT_VOICE, self._status, keep=True)

    @property
    def status(self) -> VoiceStatus:
        """화면에 알리는 지금의 음성 상태."""
        return self._status

    def add_status_listener(self, listener: Callable[[VoiceStatus], None]) -> None:
        """
        음성 상태가 바뀔 때마다 불릴 함수를 등록합니다.

        @param listener: 바뀐 상태를 받는 함수. 오래 걸리는 일은 따로 띄워야 합니다.
        """
        self._listeners.append(listener)

    @contextmanager
    def activity(self, activity: VoiceActivity, *, title: str | None = None) -> Iterator[None]:
        """
        프라이데이가 일하는 동안을 감쌉니다. 감싼 동안 화면에 그 일을 보입니다.

        @param activity: 하고 있는 일
        @param title: 수행하는 일의 이름. 넘기면 화면이 무엇을 얼마나 오래 하는지 보입니다(AG-02).
        """
        work = WorkStatus(title=title, started_at=self._now()) if title is not None else None
        activity_id = self._begin_activity(_Activity(kind=activity, work=work))
        try:
            yield
        finally:
            self._end_activity(activity_id)

    def _begin_activity(self, activity: _Activity) -> int:
        activity_id = self._next_activity_id
        self._next_activity_id += 1
        self._activities[activity_id] = activity
        self._refresh()
        return activity_id

    def _end_activity(self, activity_id: int) -> None:
        if self._activities.pop(activity_id, None) is not None:
            self._refresh()

    def _resolve(self) -> VoiceStatus:
        current = next(reversed(self._activities.values()), None)
        current_kind = current.kind if current is not None else None
        state = resolve_voice_state(listening=self._listening, activity=current_kind)

        # 후속 대기의 남은 시간 표시는 듣는 중으로 보일 때만 붙입니다.
        is_follow_up = current is None and self._listening is ListeningState.FOLLOW_UP
        follow_up_seconds = self._follow_up_seconds if is_follow_up else None
        # 하는 일의 이름은 화면에 수행 중으로 보일 때만 붙입니다.
        is_working = current is not None and state is VoiceState.WORKING
        work = current.work if current is not None and is_working else None
        # 호출어 준비 중은 호스트 에이전트가 듣기 상태를 알린 동안에만 보입니다.
        wake_preparing = self._listening is not None and not self._wake_ready
        return VoiceStatus(
            state=state,
            follow_up_seconds=follow_up_seconds,
            work=work,
            wake_preparing=wake_preparing,
        )

    def _refresh(self) -> None:
        """상태를 다시 정하고, 바뀌었으면 화면에 알립니다."""
        status = self._resolve()
        if status == self._status:
            return
        self._status = status
        self._stream.publish(EVENT_VOICE, status, keep=True)
        for listener in self._listeners:
            listener(status)

    def _on_connection_changed(self, is_connected: bool) -> None:
        # 새로 붙은 호스트 에이전트는 소리 장치가 준비되면 듣기 상태를 알립니다. 그때까지는 모르는 상태입니다.
        self._listening = None
        self._follow_up_seconds = None
        self._wake_ready = True
        logger.info("음성 세션: 호스트 에이전트 %s", "붙음" if is_connected else "떨어짐")
        self._refresh()

    async def _on_listening(
        self, payload: VoiceListening, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        self._listening = payload.state
        self._follow_up_seconds = payload.follow_up_seconds
        self._wake_ready = payload.wake_ready
        self._refresh()

    async def _on_levels(
        self, payload: AudioLevels, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 지금 상태에서 막대를 움직이는 소리가 아니면 버립니다. 듣는 중이 아닐 때의 주변 소리는 화면에 가지 않습니다.
        if level_source_for(self._status.state) is not payload.source:
            return
        sample = LevelSample(source=payload.source, overall=payload.overall, bands=payload.bands)
        self._stream.publish(EVENT_LEVEL, sample, keep=False)
