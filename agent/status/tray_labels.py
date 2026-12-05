"""
@file tray_labels.py
@description 상태 표시와 긴급 정지(HST-STAT-01) — 트레이 아이콘의 풍선 글과 메뉴에 쓰는 글입니다(UI-08, UI-14).
@module agent.status.tray_labels

상태의 이름은 화면의 마크 아래에 적는 글(web의 `hud.voice.states`)과 같게 둡니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from agent.status.ports import TrayView
from shared.config.settings import Locale
from shared.domain.voice import VoiceState

APP_NAME = "FRIDAY"


@dataclass(frozen=True)
class TrayLabels:
    """
    트레이에 쓰는 글 한 벌.

    @param states: 상태의 이름
    @param status_line: 메뉴 맨 위의 상태 줄. `{state}` 자리에 상태의 이름이 들어갑니다.
    @param open_screen: 최대화 모드로 여는 줄
    @param mute: 음소거 줄
    @param quit: 종료 줄
    """

    states: Mapping[VoiceState, str]
    status_line: str
    open_screen: str
    mute: str
    quit: str


_KO = TrayLabels(
    states={
        VoiceState.IDLE: "대기 중",
        VoiceState.LISTENING: "인식 중",
        VoiceState.THINKING: "생각 중",
        VoiceState.SPEAKING: "발화 중",
        VoiceState.WORKING: "수행 중",
        VoiceState.APPROVAL: "승인 대기",
        VoiceState.MUTED: "음소거",
        VoiceState.UNAVAILABLE: "연결 끊김",
    },
    status_line="상태: {state}",
    open_screen="최대화 모드 열기",
    mute="음소거",
    quit="종료",
)

_EN = TrayLabels(
    states={
        VoiceState.IDLE: "Standby",
        VoiceState.LISTENING: "Listening",
        VoiceState.THINKING: "Thinking",
        VoiceState.SPEAKING: "Speaking",
        VoiceState.WORKING: "Working",
        VoiceState.APPROVAL: "Awaiting approval",
        VoiceState.MUTED: "Muted",
        VoiceState.UNAVAILABLE: "Disconnected",
    },
    status_line="Status: {state}",
    open_screen="Open maximized mode",
    mute="Mute",
    quit="Quit",
)

_LABELS = {Locale.KO: _KO, Locale.EN: _EN}


def tray_labels(locale: Locale) -> TrayLabels:
    """
    표시 언어에 맞는 글을 고릅니다.

    @param locale: 표시 언어
    @returns: 그 언어의 글 한 벌
    """
    return _LABELS[locale]


def status_line(labels: TrayLabels, view: TrayView) -> str:
    """
    메뉴 맨 위의 상태 줄을 만듭니다.

    @param labels: 글 한 벌
    @param view: 트레이에 보일 것
    @returns: "상태: 대기 중" 같은 글
    """
    return labels.status_line.format(state=labels.states[view.state])


def tray_title(labels: TrayLabels, view: TrayView) -> str:
    """
    아이콘에 마우스를 올리면 보이는 글을 만듭니다.

    @param labels: 글 한 벌
    @param view: 트레이에 보일 것
    @returns: "FRIDAY · 대기 중" 같은 글
    """
    return f"{APP_NAME} · {labels.states[view.state]}"
