"""
@file windows_program_volumes.py
@description 소리(HST-AUD-04) — Windows에서 다른 프로그램들의 음량을 읽고 바꾸는 어댑터입니다(VR-17).
@module agent.audio.windows_program_volumes

Windows의 음량 조합기에 보이는 프로그램별 음량(Core Audio의 소리 세션, pycaw)을 다룹니다.
기본 출력 장치의 세션만 봅니다. 이 프로세스(프라이데이의 음성과 알람음)의 세션은 뺍니다.
Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_program_volumes`가 None을 내줌).
"""

import os
import sys
from collections.abc import Mapping

from agent.audio.ports import ProgramSound, ProgramVolumes

# 소리 세션의 상태(AudioSessionState).
_STATE_ACTIVE = 1
_STATE_EXPIRED = 2


def build_program_volumes() -> ProgramVolumes | None:
    """
    이 운영체제에서 다른 프로그램의 음량을 다루는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(다른 소리를 낮추지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsProgramVolumes(own_process_id=os.getpid())
    else:
        return None


if sys.platform == "win32":
    import threading
    from collections.abc import Iterator
    from typing import Any

    import comtypes
    from pycaw.pycaw import AudioUtilities

    # 스레드마다 COM을 한 번 준비했는지 적어 둡니다(음량을 다루는 일은 스레드 묶음에서 돕니다).
    _com_state = threading.local()

    def _ensure_com() -> None:
        if not getattr(_com_state, "is_ready", False):
            comtypes.CoInitialize()
            _com_state.is_ready = True

    class WindowsProgramVolumes:
        """Core Audio의 소리 세션으로 `ProgramVolumes` 약속을 지킵니다."""

        def __init__(self, *, own_process_id: int) -> None:
            """
            @param own_process_id: 이 프로세스의 번호. 이 프로세스가 내는 소리는 다루지 않습니다.
            """
            self._own_process_id = own_process_id

        def read(self) -> list[ProgramSound]:
            """소리를 낸 적이 있는 다른 프로그램들의 음량을 읽습니다."""
            sounds: dict[str, ProgramSound] = {}
            for key, session in self._other_sessions():
                try:
                    state = int(session.State)
                    volume = float(session.SimpleAudioVolume.GetMasterVolume())
                except comtypes.COMError:
                    # 읽는 사이에 사라진 세션은 건너뜁니다.
                    continue
                if state == _STATE_EXPIRED:
                    continue
                # 한 프로그램이 세션을 여럿 두면 음량은 같고, 하나라도 소리를 내면 내는 것으로 봅니다.
                known = sounds.get(key)
                was_playing = known is not None and known.is_playing
                is_playing = state == _STATE_ACTIVE or was_playing
                sounds[key] = ProgramSound(key=key, volume=volume, is_playing=is_playing)
            return list(sounds.values())

        def write(self, volumes: Mapping[str, float]) -> None:
            """프로그램들의 음량을 바꿉니다. 지금 없는 프로그램은 건너뜁니다."""
            for key, session in self._other_sessions():
                level = volumes.get(key)
                if level is None:
                    continue
                try:
                    session.SimpleAudioVolume.SetMasterVolume(min(max(level, 0.0), 1.0), None)
                except comtypes.COMError:
                    # 바꾸는 사이에 사라진 세션은 건너뜁니다.
                    continue

        def _other_sessions(self) -> Iterator[tuple[str, Any]]:
            """
            기본 출력 장치의 소리 세션 가운데 다른 프로그램의 것을 내줍니다.

            @returns: (프로그램을 가리키는 값, 세션)의 흐름
            @raises OSError: 세션의 목록을 읽지 못했을 때
            """
            _ensure_com()
            try:
                sessions = AudioUtilities.GetAllSessions()
            except comtypes.COMError as error:
                raise OSError("다른 프로그램의 소리를 읽지 못했습니다.") from error
            for session in sessions:
                try:
                    if int(session.ProcessId) == self._own_process_id:
                        continue
                    key = str(session.Identifier)
                except comtypes.COMError:
                    continue
                yield key, session
