"""
@file image_codec.py
@description 화면(HST-SCR-01) — 찍은 그림을 겹치고, 줄이고, PNG로 묶는 계산입니다. 운영체제를 건드리지 않습니다.
@module agent.screen.image_codec
"""

import struct
import zlib

import numpy as np
import numpy.typing as npt

from agent.screen.ports import BYTES_PER_PIXEL, RawImage

type Pixels = npt.NDArray[np.uint8]

_OPAQUE = 255
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_BIT_DEPTH = 8
_PNG_COLOR_RGB = 2
_PNG_COMPRESSION_LEVEL = 6
_RGB_CHANNELS = 3


def to_pixels(image: RawImage) -> Pixels:
    """
    그림을 (높이, 너비, 4) 모양의 배열로 바꿉니다. 고쳐도 되는 새 배열입니다.

    @param image: 그림
    """
    flat = np.frombuffer(image.bgra, dtype=np.uint8)
    return flat.reshape(image.height, image.width, BYTES_PER_PIXEL).copy()


def to_image(pixels: Pixels) -> RawImage:
    """
    배열을 그림으로 바꿉니다.

    @param pixels: (높이, 너비, 4) 모양의 배열
    """
    height, width = int(pixels.shape[0]), int(pixels.shape[1])
    return RawImage(width=width, height=height, bgra=pixels.tobytes())


def blank(width: int, height: int, *, gray: int) -> Pixels:
    """
    한 가지 회색으로 채운 바탕을 만듭니다.

    @param width: 너비(화소)
    @param height: 높이(화소)
    @param gray: 밝기(0~255)
    """
    canvas = np.full((height, width, BYTES_PER_PIXEL), gray, dtype=np.uint8)
    canvas[:, :, BYTES_PER_PIXEL - 1] = _OPAQUE
    return canvas


def paste(canvas: Pixels, piece: RawImage, left: int, top: int) -> None:
    """
    바탕 위에 그림 한 장을 얹습니다. 바탕 밖으로 나가는 부분은 잘라 냅니다.

    @param canvas: 바탕. 이 배열을 고칩니다.
    @param piece: 얹을 그림
    @param left: 바탕 안에서 그림의 왼쪽 끝이 놓일 자리
    @param top: 바탕 안에서 그림의 위쪽 끝이 놓일 자리
    """
    canvas_height, canvas_width = int(canvas.shape[0]), int(canvas.shape[1])

    # 1) 바탕과 겹치는 자리를 셉니다.
    start_x, start_y = max(left, 0), max(top, 0)
    end_x = min(left + piece.width, canvas_width)
    end_y = min(top + piece.height, canvas_height)
    if start_x >= end_x or start_y >= end_y:
        return

    # 2) 겹치는 부분만 옮깁니다.
    source = to_pixels(piece)[start_y - top : end_y - top, start_x - left : end_x - left]
    canvas[start_y:end_y, start_x:end_x] = source


def fitted_size(width: int, height: int, max_long_side: int) -> tuple[int, int]:
    """
    긴 변이 한도를 넘지 않게 줄였을 때의 크기를 셉니다. 넘지 않으면 그대로입니다.

    @param width: 지금 너비
    @param height: 지금 높이
    @param max_long_side: 긴 변의 한도
    @returns: (너비, 높이)
    """
    long_side = max(width, height)
    if long_side <= max_long_side:
        return width, height
    scale = max_long_side / long_side
    return max(1, round(width * scale)), max(1, round(height * scale))


def _box_reduce(pixels: Pixels, factor: int) -> Pixels:
    """가로세로를 정수 배로 줄입니다. 묶은 화소의 평균을 써서 글자가 뭉개지지 않게 합니다."""
    height = int(pixels.shape[0]) // factor * factor
    width = int(pixels.shape[1]) // factor * factor
    blocks = pixels[:height, :width].reshape(
        height // factor, factor, width // factor, factor, BYTES_PER_PIXEL
    )
    mean = blocks.astype(np.uint32).sum(axis=(1, 3)) // (factor * factor)
    return mean.astype(np.uint8)


def _sample_positions(
    source: int, target: int
) -> tuple[npt.NDArray[np.intp], npt.NDArray[np.intp], npt.NDArray[np.float32]]:
    """줄인 그림의 화소마다, 원래 그림에서 섞을 두 화소의 자리와 섞는 몫을 셉니다."""
    centers = (np.arange(target, dtype=np.float32) + 0.5) * (source / target) - 0.5
    centers = np.clip(centers, 0, source - 1)
    lower = np.floor(centers).astype(np.intp)
    upper = np.minimum(lower + 1, source - 1)
    return lower, upper, (centers - lower).astype(np.float32)


def _resample(pixels: Pixels, width: int, height: int) -> Pixels:
    """이웃한 화소를 섞어 원하는 크기로 맞춥니다."""
    top, bottom, y_share = _sample_positions(int(pixels.shape[0]), height)
    left, right, x_share = _sample_positions(int(pixels.shape[1]), width)
    source = pixels.astype(np.float32)

    # 1) 세로로 먼저 섞고, 2) 가로로 섞습니다.
    y_weight = y_share[:, None, None]
    rows = source[top] * (1 - y_weight) + source[bottom] * y_weight
    x_weight = x_share[None, :, None]
    mixed = rows[:, left] * (1 - x_weight) + rows[:, right] * x_weight
    return np.clip(np.rint(mixed), 0, _OPAQUE).astype(np.uint8)


def shrink(image: RawImage, max_long_side: int) -> RawImage:
    """
    그림의 긴 변이 한도를 넘으면 비율을 지키며 줄입니다.

    @param image: 그림
    @param max_long_side: 긴 변의 한도(화소)
    @returns: 줄인 그림. 넘지 않으면 받은 그림 그대로
    """
    width, height = fitted_size(image.width, image.height, max_long_side)
    if (width, height) == (image.width, image.height):
        return image

    # 1) 많이 줄일 때는 먼저 정수 배로 묶어 줄입니다.
    pixels = to_pixels(image)
    factor = min(image.width // width, image.height // height)
    if factor >= 2:
        pixels = _box_reduce(pixels, factor)

    # 2) 남은 차이를 맞춥니다.
    if (int(pixels.shape[1]), int(pixels.shape[0])) != (width, height):
        pixels = _resample(pixels, width, height)
    return to_image(pixels)


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    """PNG의 조각 하나를 만듭니다(길이, 종류, 내용, 검사 값)."""
    checksum = zlib.crc32(kind + body)
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def encode_png(image: RawImage) -> bytes:
    """
    그림을 PNG로 묶습니다. 투명도는 버립니다.

    @param image: 그림
    @returns: PNG 파일의 바이트
    """
    # 1) 파랑·초록·빨강을 빨강·초록·파랑 순서로 바꾸고, 줄마다 앞에 거르기 방식(없음)을 적습니다.
    rgb = to_pixels(image)[:, :, [2, 1, 0]]
    rows = np.zeros((image.height, 1 + image.width * _RGB_CHANNELS), dtype=np.uint8)
    rows[:, 1:] = rgb.reshape(image.height, image.width * _RGB_CHANNELS)

    # 2) 머리, 내용, 끝을 잇습니다.
    header = struct.pack(
        ">IIBBBBB", image.width, image.height, _PNG_BIT_DEPTH, _PNG_COLOR_RGB, 0, 0, 0
    )
    body = zlib.compress(rows.tobytes(), _PNG_COMPRESSION_LEVEL)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", body)
        + _png_chunk(b"IEND", b"")
    )
