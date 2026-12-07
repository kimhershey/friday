"""
@file status_board.py
@description 상태 표시(HST-STAT-01) — 백엔드가 알린 음성 상태, 호스트 에이전트의 듣기 상태, 연결 여부를 모아 트레이에 보일 상태를 정합니다.
@module agent.status.status_board
"""

from agent.status.ports import TrayView
from shared.domain.display import ScreenMode, SecondaryView
from shared.domain.voice import ListeningState, VoiceState, resolve_voice_state


def resolve_tray_state(
    *,
    is_connected: bool,
    reported: VoiceState | None,
    listening: ListeningState | None,
) -> VoiceState:
    """
    트레이에 보일 상태를 정합니다.

    @param is_connected: 백엔드와 연결돼 있는지
    @param reported: 백엔드가 알린 음성 상태. 아직 알리지 않았으면 None
    @param listening: 호스트 에이전트의 듣기 상태. 음성 대화 없이 돌면 None
    @returns: 트레이에 보일 상태
    """
    # 1) 음소거는 이 PC에서 켜고 끄므로, 백엔드가 응답하지 않아도 그대로 보입니다(NF-11).
    if listening is ListeningState.MUTED:
        return VoiceState.MUTED

    # 2) 백엔드와 끊겼으면 음성 대화를 할 수 없습니다.
    if not is_connected:
        return VoiceState.UNAVAILABLE

    # 3) 백엔드가 아직 알리지 않았으면 듣기 상태로 어림합니다. 백엔드의 "쓸 수 없음"과 "음소거"는
    #    이쪽이 알린 듣기 상태에서 나온 것이라, 이쪽의 지금 상태와 다르면 백엔드가 뒤처진 것입니다.
    is_echo_of_listening = reported in (VoiceState.UNAVAILABLE, VoiceState.MUTED)
    is_backend_behind = is_echo_of_listening and listening is not None
    if reported is None or is_backend_behind:
        return resolve_voice_state(listening=listening, activity=None)

    # 4) 그 밖에는 백엔드가 알린 상태가 화면의 마크와 같은 상태입니다.
    return reported


class StatusBoard:
    """트레이에 보일 상태를 모아 두는 곳."""

    def __init__(self, *, initial_mode: ScreenMode) -> None:
        """
        @param initial_mode: 백엔드가 화면 모드를 알리기 전의 모드
        """
        self._reported: VoiceState | None = None
        self._mode = initial_mode
        self._is_mode_known = False
        # 백엔드가 알리기 전에는 보조 모니터에 아무것도 띄우지 않습니다.
        self._secondary = SecondaryView.NONE

    @property
    def mode(self) -> ScreenMode:
        """지금의 화면 모드."""
        return self._mode

    @property
    def is_mode_known(self) -> bool:
        """화면 모드를 한 번이라도 들었는지. 백엔드가 알리거나 사용자가 바꾸기 전에는 처음의 값일 뿐입니다."""
        return self._is_mode_known

    @property
    def secondary(self) -> SecondaryView:
        """보조 모니터에 띄울 것(UI-11)."""
        return self._secondary

    def set_secondary(self, secondary: SecondaryView) -> None:
        """백엔드가 알린 보조 모니터에 띄울 것을 적습니다."""
        self._secondary = secondary

    def set_reported(self, state: VoiceState | None) -> None:
        """
        백엔드가 알린 음성 상태를 적습니다.

        @param state: 알린 상태. 연결이 끊겨 모르게 됐으면 None
        """
        self._reported = state

    def set_mode(self, mode: ScreenMode) -> None:
        """화면 모드를 적습니다."""
        self._mode = mode
        self._is_mode_known = True

    def view(self, *, is_connected: bool, listening: ListeningState | None) -> TrayView:
        """
        지금 트레이에 보일 것을 만듭니다.

        @param is_connected: 백엔드와 연결돼 있는지
        @param listening: 호스트 에이전트의 듣기 상태. 음성 대화 없이 돌면 None
        @returns: 트레이에 보일 상태, 음소거 여부, 화면 모드
        """
        reported = self._reported if is_connected else None
        state = resolve_tray_state(
            is_connected=is_connected, reported=reported, listening=listening
        )
        return TrayView(
            state=state,
            is_muted=listening is ListeningState.MUTED,
            mode=self._mode,
        )
