"""
@file tray_image.py
@description 상태 표시와 긴급 정지(HST-STAT-01) — 트레이 아이콘의 그림을 상태에 맞게 그립니다(UI-14).
@module agent.status.tray_image

화면의 FRIDAY 마크처럼 고리 하나로 그립니다. 색은 어두운 테마의 마크 색(`web/src/common/styles/tokens.css`)을
따르고, 음소거와 연결 끊김은 회색입니다. 그리기만 하므로 어느 운영체제에서도 테스트합니다.
"""

from dataclasses import dataclass

from PIL import Image, ImageDraw

from shared.domain.voice import VoiceState

TRAY_IMAGE_SIZE = 64
# 그릴 때 키우는 배수.
_OVERSAMPLE = 4

type Color = tuple[int, int, int, int]

_ACCENT: Color = (0xF5, 0x9A, 0x23, 0xFF)
_ACTIVE: Color = (0xFF, 0xB0, 0x20, 0xFF)
_SPEAK: Color = (0xFF, 0x6A, 0x1A, 0xFF)
_GRAY: Color = (0x8A, 0x8A, 0x8A, 0xFF)
_BACKDROP: Color = (0x0D, 0x0C, 0x0B, 0xD8)


@dataclass(frozen=True)
class _Look:
    """
    상태 하나의 모습.

    @param ring: 고리의 색
    @param has_core: 가운데를 채울지. 듣거나 말하거나 일하는 동안 채웁니다.
    @param is_struck: 빗금을 그을지(음소거)
    @param is_open: 고리의 한쪽을 틔울지(연결 끊김)
    """

    ring: Color
    has_core: bool = False
    is_struck: bool = False
    is_open: bool = False


_LOOKS = {
    VoiceState.IDLE: _Look(ring=_ACCENT),
    VoiceState.LISTENING: _Look(ring=_ACTIVE, has_core=True),
    VoiceState.THINKING: _Look(ring=_ACTIVE, has_core=True),
    VoiceState.WORKING: _Look(ring=_ACTIVE, has_core=True),
    VoiceState.APPROVAL: _Look(ring=_ACTIVE, has_core=True),
    VoiceState.SPEAKING: _Look(ring=_SPEAK, has_core=True),
    VoiceState.MUTED: _Look(ring=_GRAY, is_struck=True),
    VoiceState.UNAVAILABLE: _Look(ring=_GRAY, is_open=True),
}


def draw_tray_image(state: VoiceState, size: int = TRAY_IMAGE_SIZE) -> Image.Image:
    """
    그 상태의 트레이 아이콘을 그립니다.

    @param state: 프라이데이의 상태
    @param size: 한 변의 길이(픽셀)
    @returns: 투명한 바탕의 정사각형 그림
    """
    look = _LOOKS[state]
    # 크게 그린 뒤 줄여, 작은 아이콘에서도 고리의 가장자리가 매끄럽게 보이게 합니다.
    canvas = size * _OVERSAMPLE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    margin = canvas // 16
    width = max(2, canvas // 8)
    box = (margin, margin, canvas - margin - 1, canvas - margin - 1)

    # 1) 어두운 바탕의 원. 밝은 작업 표시줄에서도 고리가 보이게 합니다.
    draw.ellipse(box, fill=_BACKDROP)

    # 2) 고리. 연결이 끊겼으면 아래쪽을 틔웁니다.
    if look.is_open:
        draw.arc(box, start=135, end=45, fill=look.ring, width=width)
    else:
        draw.ellipse(box, outline=look.ring, width=width)

    # 3) 가운데의 점
    if look.has_core:
        inset = canvas * 5 // 16
        draw.ellipse((inset, inset, canvas - inset - 1, canvas - inset - 1), fill=look.ring)

    # 4) 음소거의 빗금
    if look.is_struck:
        edge = canvas // 4
        draw.line((edge, canvas - edge, canvas - edge, edge), fill=look.ring, width=width)
    return image.resize((size, size), Image.Resampling.LANCZOS)
