"""
@file test_tray.py
@description 트레이 아이콘(HST-STAT-01)의 글과 그림이 상태마다 갖춰져 있고 서로 가려지는지 확인합니다(UI-14).
@module agent.tests.test_tray

실제 트레이에는 띄우지 않습니다. 글과 그림만 봅니다.
"""

import pytest

from agent.status.assembly import build_status_devices
from agent.status.ports import TrayView
from agent.status.pystray_tray import build_tray_icon
from agent.status.tray_image import TRAY_IMAGE_SIZE, draw_tray_image
from agent.status.tray_labels import status_line, tray_labels, tray_title
from shared.config.settings import AgentStatusSettings, Locale
from shared.domain.display import ScreenMode
from shared.domain.voice import VoiceState


@pytest.mark.parametrize("locale", list(Locale))
def test_every_state_has_a_name_in_every_language(locale: Locale) -> None:
    labels = tray_labels(locale)

    assert set(labels.states) == set(VoiceState)
    assert all(name != "" for name in labels.states.values())
    assert "{state}" in labels.status_line
    assert "" not in (labels.open_screen, labels.mute, labels.quit)


def test_the_status_line_and_the_title_name_the_state() -> None:
    labels = tray_labels(Locale.KO)
    view = TrayView(state=VoiceState.LISTENING, is_muted=False, mode=ScreenMode.MINIMIZED)

    assert status_line(labels, view) == "상태: 인식 중"
    assert tray_title(labels, view) == "FRIDAY · 인식 중"
    assert tray_title(tray_labels(Locale.EN), view) == "FRIDAY · Listening"


@pytest.mark.parametrize("state", list(VoiceState))
def test_every_state_has_an_icon(state: VoiceState) -> None:
    image = draw_tray_image(state)

    assert image.size == (TRAY_IMAGE_SIZE, TRAY_IMAGE_SIZE)
    assert image.mode == "RGBA"
    # 네 귀퉁이는 비치고, 고리가 지나는 위쪽 가운데는 칠해져 있습니다.
    assert image.getpixel((0, 0)) == (0, 0, 0, 0)
    assert image.getpixel((TRAY_IMAGE_SIZE // 2, TRAY_IMAGE_SIZE // 16 + 2)) != (0, 0, 0, 0)


def test_states_a_person_must_tell_apart_look_different() -> None:
    idle = draw_tray_image(VoiceState.IDLE).tobytes()
    listening = draw_tray_image(VoiceState.LISTENING).tobytes()
    speaking = draw_tray_image(VoiceState.SPEAKING).tobytes()
    muted = draw_tray_image(VoiceState.MUTED).tobytes()
    unavailable = draw_tray_image(VoiceState.UNAVAILABLE).tobytes()

    assert len({idle, listening, speaking, muted, unavailable}) == 5


def test_the_icon_can_be_drawn_small() -> None:
    assert draw_tray_image(VoiceState.MUTED, size=16).size == (16, 16)


def test_there_is_no_tray_outside_windows() -> None:
    assert build_tray_icon(tray_labels(Locale.KO)) is None

    devices = build_status_devices(AgentStatusSettings(_env_file=None), Locale.KO)
    assert not devices.is_available
