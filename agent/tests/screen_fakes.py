"""
@file screen_fakes.py
@description 화면 캡처 테스트가 함께 쓰는 가짜 화면입니다. 실제 화면은 찍지 않습니다(VI-01, VI-02).
@module agent.tests.screen_fakes

창마다 한 가지 밝기로 칠한 그림을 내줍니다. 호스트 에이전트의 테스트와 통합 테스트가 함께 씁니다.
"""

import struct
import zlib

from agent.screen.ports import BYTES_PER_PIXEL, RawElement, RawImage, Surface
from shared.protocol.host_control import ScreenRect

PRIMARY_MONITOR = ScreenRect(left=0, top=0, width=1920, height=1080)
SECOND_MONITOR = ScreenRect(left=1920, top=0, width=2560, height=1440)
# 모니터에 보이는 그대로 찍었을 때의 밝기(창을 따로 찍은 그림과 가려 보려고 다르게 둠).
AREA_GRAY = 250

_PNG_SIGNATURE_BYTES = 8
_RGB_CHANNELS = 3


def solid(width: int, height: int, gray: int) -> RawImage:
    """한 가지 밝기로 칠한 그림을 만듭니다."""
    return RawImage(
        width=width, height=height, bgra=bytes([gray]) * (width * height * BYTES_PER_PIXEL)
    )


class FakeScreen:
    """떠 있는 창과 그 그림, 화면 요소를 흉내 내는 가짜 화면."""

    def __init__(self) -> None:
        # 앞에 있는 창부터.
        self.shown: list[Surface] = []
        self.displays = [PRIMARY_MONITOR, SECOND_MONITOR]
        # 창마다 칠할 밝기. 없으면 100.
        self.grays: dict[int, int] = {}
        # 따로 찍어 주지 않는 창.
        self.unprintable: set[int] = set()
        self.elements: dict[int, list[RawElement]] = {}
        self.unreadable: set[int] = set()
        self.window_grabs: list[int] = []
        self.area_grabs: list[ScreenRect] = []
        self.element_reads: list[tuple[int, int]] = []
        self.failure: OSError | None = None

    def surfaces(self) -> list[Surface]:
        return list(self.shown)

    def monitors(self) -> list[ScreenRect]:
        return list(self.displays)

    def grab_window(self, surface: Surface) -> RawImage | None:
        if self.failure is not None:
            raise self.failure
        self.window_grabs.append(surface.handle)
        if surface.handle in self.unprintable:
            return None
        return solid(surface.rect.width, surface.rect.height, self.grays.get(surface.handle, 100))

    def grab_area(self, rect: ScreenRect) -> RawImage:
        if self.failure is not None:
            raise self.failure
        self.area_grabs.append(rect)
        return solid(rect.width, rect.height, AREA_GRAY)

    def read(self, surface: Surface, limit: int) -> list[RawElement]:
        self.element_reads.append((surface.handle, limit))
        if surface.handle in self.unreadable:
            raise OSError("화면 요소를 읽지 못했습니다.")
        return list(self.elements.get(surface.handle, []))[:limit]


class DecodedPng:
    """테스트가 PNG의 내용을 들여다보려고 푼 그림."""

    def __init__(self, data: bytes) -> None:
        """
        @param data: PNG 파일의 바이트(거르기 없는 8비트 RGB만 풉니다)
        """
        position = _PNG_SIGNATURE_BYTES
        body = b""
        self.width = 0
        self.height = 0
        while position < len(data):
            (length,) = struct.unpack(">I", data[position : position + 4])
            kind = data[position + 4 : position + 8]
            chunk = data[position + 8 : position + 8 + length]
            (checksum,) = struct.unpack(">I", data[position + 8 + length : position + 12 + length])
            assert zlib.crc32(kind + chunk) == checksum
            if kind == b"IHDR":
                self.width, self.height = struct.unpack(">II", chunk[:8])
            if kind == b"IDAT":
                body += chunk
            position += 12 + length
        self._rows = zlib.decompress(body)
        self._stride = 1 + self.width * _RGB_CHANNELS

    def rgb(self, x: int, y: int) -> tuple[int, int, int]:
        """한 화소의 빨강, 초록, 파랑."""
        start = y * self._stride + 1 + x * _RGB_CHANNELS
        red, green, blue = self._rows[start : start + _RGB_CHANNELS]
        return red, green, blue
