"""
@file test_image_codec.py
@description 찍은 그림을 겹치고, 줄이고, PNG로 묶는 계산을 확인합니다(HST-SCR-01).
@module agent.tests.test_image_codec
"""

import pytest

from agent.screen.image_codec import (
    blank,
    encode_png,
    fitted_size,
    paste,
    shrink,
    to_image,
    to_pixels,
)
from agent.screen.ports import RawImage
from agent.screen.windows_screen_grabber import crop_rows
from agent.tests.screen_fakes import DecodedPng, solid


def _pixel(blue: int, green: int, red: int) -> bytes:
    return bytes([blue, green, red, 255])


def test_an_image_must_match_its_size() -> None:
    with pytest.raises(ValueError, match="바이트 수"):
        RawImage(width=2, height=2, bgra=b"\x00" * 15)
    with pytest.raises(ValueError, match="1 이상"):
        RawImage(width=0, height=2, bgra=b"")


@pytest.mark.parametrize(
    ("size", "limit", "expected"),
    [
        ((800, 600), 1280, (800, 600)),
        ((2560, 1440), 1280, (1280, 720)),
        ((600, 1800), 900, (300, 900)),
        ((5000, 3), 1000, (1000, 1)),
    ],
)
def test_the_long_side_is_fitted_keeping_the_shape(
    size: tuple[int, int], limit: int, expected: tuple[int, int]
) -> None:
    assert fitted_size(*size, limit) == expected


def test_a_small_image_is_left_as_it_is() -> None:
    image = solid(40, 30, 77)

    assert shrink(image, 64) is image


def test_halving_averages_each_block_of_pixels() -> None:
    # 2x2 그림의 네 화소가 한 화소로 묶이면 평균이 됩니다.
    bgra = _pixel(0, 0, 0) + _pixel(100, 40, 0) + _pixel(100, 40, 0) + _pixel(200, 80, 0)
    image = RawImage(width=2, height=2, bgra=bgra)

    small = shrink(image, 1)

    assert (small.width, small.height) == (1, 1)
    assert tuple(small.bgra[:3]) == (100, 40, 0)


def test_any_size_is_reached_and_a_flat_colour_stays_flat() -> None:
    small = shrink(solid(1000, 700, 90), 333)

    assert (small.width, small.height) == (333, 233)
    assert set(small.bgra) == {90}


def test_pasting_cuts_what_falls_outside_the_canvas() -> None:
    canvas = blank(4, 3, gray=10)

    paste(canvas, solid(3, 3, 200), left=2, top=-1)
    paste(canvas, solid(2, 2, 50), left=10, top=10)

    rows = [[int(canvas[y, x, 0]) for x in range(4)] for y in range(3)]
    assert rows == [[10, 10, 200, 200], [10, 10, 200, 200], [10, 10, 10, 10]]


def test_pixels_round_trip() -> None:
    image = RawImage(width=2, height=1, bgra=_pixel(1, 2, 3) + _pixel(4, 5, 6))

    assert to_image(to_pixels(image)) == image


def test_a_png_holds_the_colours_in_red_green_blue_order() -> None:
    bgra = _pixel(10, 20, 30) + _pixel(40, 50, 60) + _pixel(70, 80, 90) + _pixel(1, 2, 3)
    image = RawImage(width=2, height=2, bgra=bgra)

    decoded = DecodedPng(encode_png(image))

    assert (decoded.width, decoded.height) == (2, 2)
    assert decoded.rgb(0, 0) == (30, 20, 10)
    assert decoded.rgb(1, 0) == (60, 50, 40)
    assert decoded.rgb(0, 1) == (90, 80, 70)
    assert decoded.rgb(1, 1) == (3, 2, 1)


def test_cropping_takes_the_asked_rows() -> None:
    # 3x2 그림에서 오른쪽 두 칸만 자릅니다.
    row_one = _pixel(1, 0, 0) + _pixel(2, 0, 0) + _pixel(3, 0, 0)
    row_two = _pixel(4, 0, 0) + _pixel(5, 0, 0) + _pixel(6, 0, 0)

    cropped = crop_rows(row_one + row_two, 3, 2, left=1, top=0, crop_width=2, crop_height=2)

    assert cropped == _pixel(2, 0, 0) + _pixel(3, 0, 0) + _pixel(5, 0, 0) + _pixel(6, 0, 0)


def test_cropping_outside_the_image_is_refused() -> None:
    bits = b"\x00" * (3 * 2 * 4)

    assert crop_rows(bits, 3, 2, left=2, top=0, crop_width=2, crop_height=2) is None
    assert crop_rows(bits, 3, 2, left=-1, top=0, crop_width=2, crop_height=2) is None
    assert crop_rows(bits, 3, 2, left=0, top=0, crop_width=3, crop_height=2) is bits
