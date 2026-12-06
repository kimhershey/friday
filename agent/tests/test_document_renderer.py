"""
@file test_document_renderer.py
@description 그림 파일과 PDF를 한 쪽씩 꺼내는 구현(HST-CTL-03)을 실제 파일로 확인합니다(VI-03).
@module agent.tests.test_document_renderer

시험용 폴더 안에 작은 PDF와 그림 파일을 만들어 읽습니다.
"""

import io
import os
from collections.abc import Awaitable
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from agent.control.document_renderer import (
    LocalDocumentRenderer,
    clean_page_text,
    count_letters,
)
from agent.control.ports import ControlError
from agent.tests.document_files import drawn_page, text_pdf, write_scanned_pdf
from shared.protocol.host_control import ControlErrorCode
from shared.protocol.host_document import (
    DOCUMENT_PAGE_TEXT_MAX_CHARACTERS,
    DocumentKind,
    DocumentRenderArguments,
    DocumentRenderData,
)

_FIRST_PAGE = ("FRIDAY contract 2026", "Total amount 1,250,000 KRW")
_SECOND_PAGE = ("Signed in Seoul",)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def renderer(home: Path) -> LocalDocumentRenderer:
    return LocalDocumentRenderer(home=home)


def _ask(path: Path | str, **options: int) -> DocumentRenderArguments:
    return DocumentRenderArguments(path=str(path), **options)


def _picture(data: DocumentRenderData) -> Image.Image:
    """결과에 실린 PNG를 풀어 그림으로 엽니다."""
    assert data.image is not None
    picture = Image.open(io.BytesIO(data.image))
    picture.load()
    assert picture.format == "PNG"
    assert (picture.width, picture.height) == (data.image_width, data.image_height)
    return picture


async def _refused(work: Awaitable[DocumentRenderData]) -> ControlError:
    """읽기가 거부되는지 보고 그 오류를 돌려줍니다."""
    with pytest.raises(ControlError) as caught:
        await work
    return caught.value


# ── PDF ───────────────────────────────────────────────────────


async def test_a_pdf_page_with_text_comes_as_text_without_a_picture(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "contract.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE, _SECOND_PAGE]))

    data = await renderer.render(_ask(path, skip_image_text_characters=10))

    assert data.kind is DocumentKind.PDF
    assert (data.page, data.page_count) == (1, 2)
    assert data.path == str(path)
    assert data.text.splitlines() == list(_FIRST_PAGE)
    assert not data.text_cut
    assert data.image is None
    assert data.image_width is None


async def test_each_pdf_page_is_read_on_its_own(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "contract.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE, _SECOND_PAGE]))

    data = await renderer.render(_ask(path, page=2, skip_image_text_characters=10))

    assert (data.page, data.page_count) == (2, 2)
    assert data.text == _SECOND_PAGE[0]


async def test_a_pdf_page_is_drawn_when_a_picture_is_wanted(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "contract.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE]))

    # 글자 수의 기준을 주지 않으면 글이 있어도 그림을 함께 싣습니다.
    data = await renderer.render(_ask(path, max_long_side=1000))

    picture = _picture(data)
    assert data.text.startswith("FRIDAY contract")
    # 세로로 긴 종이(595x842)이므로 높이가 긴 변입니다.
    assert picture.height == 1000
    assert 700 <= picture.width <= 710
    # 흰 종이에 검은 글이 그려졌습니다.
    extremes = picture.convert("L").getextrema()
    assert extremes == (0, 255)


async def test_a_pdf_page_with_too_little_text_is_drawn(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "contract.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE, _SECOND_PAGE]))

    # 둘째 쪽의 글은 13자(빈칸 빼고)라 기준 40자에 못 미칩니다.
    data = await renderer.render(_ask(path, page=2, skip_image_text_characters=40))

    assert data.text == _SECOND_PAGE[0]
    assert data.image is not None


async def test_a_scanned_pdf_has_no_text_and_comes_as_a_picture(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "scan.pdf"
    write_scanned_pdf(path, ["page one", "page two", "page three"])

    data = await renderer.render(_ask(path, page=3, skip_image_text_characters=10))

    assert (data.page, data.page_count) == (3, 3)
    assert data.text == ""
    picture = _picture(data)
    assert max(picture.size) <= 1600


async def test_a_page_past_the_end_is_refused_with_the_page_count(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "contract.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE, _SECOND_PAGE]))

    error = await _refused(renderer.render(_ask(path, page=3)))

    assert error.code is ControlErrorCode.FAILED
    assert "2쪽까지" in error.detail


async def test_a_broken_pdf_is_refused(renderer: LocalDocumentRenderer, home: Path) -> None:
    path = home / "broken.pdf"
    path.write_bytes(b"%PDF-1.4\n" + os.urandom(300))

    error = await _refused(renderer.render(_ask(path)))

    assert error.code is ControlErrorCode.FAILED
    assert "깨졌거나" in error.detail


async def test_a_locked_pdf_is_told_apart(
    renderer: LocalDocumentRenderer, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = home / "locked.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE]))

    def refuse(_path: Path) -> None:
        # PDFium은 암호가 걸린 파일을 오류 번호 4로 알립니다.
        raise pdfium.PdfiumError("Failed to load document.", err_code=4)

    monkeypatch.setattr(pdfium, "PdfDocument", refuse)

    error = await _refused(renderer.render(_ask(path)))

    assert "암호가 걸린" in error.detail


# ── 그림 파일 ─────────────────────────────────────────────────


async def test_a_picture_is_shrunk_to_the_asked_size(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "scan.jpg"
    drawn_page("receipt", size=(3000, 1500)).save(path, format="JPEG")

    data = await renderer.render(_ask(path, max_long_side=1200, skip_image_text_characters=10))

    assert data.kind is DocumentKind.IMAGE
    assert (data.page, data.page_count) == (1, 1)
    assert data.text == ""
    assert _picture(data).size == (1200, 600)


async def test_a_small_picture_is_not_enlarged(renderer: LocalDocumentRenderer, home: Path) -> None:
    path = home / "small.png"
    drawn_page("memo", size=(400, 300)).save(path, format="PNG")

    data = await renderer.render(_ask(path))

    assert _picture(data).size == (400, 300)


async def test_see_through_parts_of_a_picture_become_white(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "clear.png"
    Image.new("RGBA", (300, 300), (0, 0, 0, 0)).save(path, format="PNG")

    data = await renderer.render(_ask(path))

    picture = _picture(data)
    assert picture.mode == "RGB"
    assert picture.getpixel((10, 10)) == (255, 255, 255)


async def test_a_photo_is_turned_the_way_it_was_taken(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "photo.jpg"
    photo = drawn_page("sideways", size=(600, 300))
    exif = Image.Exif()
    # 방향 6: 시계 방향으로 90도 돌려야 바로 보입니다.
    exif[0x0112] = 6
    photo.save(path, format="JPEG", exif=exif)

    data = await renderer.render(_ask(path))

    assert _picture(data).size == (300, 600)


async def test_each_sheet_of_a_tiff_is_a_page(renderer: LocalDocumentRenderer, home: Path) -> None:
    path = home / "fax.tiff"
    sheets = [drawn_page("one", size=(400, 500)), drawn_page("two", size=(500, 400))]
    sheets[0].save(path, format="TIFF", save_all=True, append_images=sheets[1:])

    data = await renderer.render(_ask(path, page=2))

    assert (data.page, data.page_count) == (2, 2)
    assert _picture(data).size == (500, 400)


async def test_a_moving_picture_is_read_as_one_page(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    path = home / "moving.gif"
    frames = [drawn_page("first", size=(200, 200)), drawn_page("second", size=(200, 200))]
    frames[0].save(path, format="GIF", save_all=True, append_images=frames[1:], duration=100)

    data = await renderer.render(_ask(path))
    error = await _refused(renderer.render(_ask(path, page=2)))

    assert data.page_count == 1
    assert "1쪽까지" in error.detail


async def test_a_picture_too_heavy_to_send_is_shrunk_further(home: Path) -> None:
    path = home / "noise.png"
    # 잘 줄지 않는 그림(무작위 점)을 만듭니다.
    Image.frombytes("RGB", (800, 800), os.urandom(800 * 800 * 3)).save(path, format="PNG")
    renderer = LocalDocumentRenderer(home=home, image_max_bytes=200_000)

    data = await renderer.render(_ask(path, max_long_side=800))

    picture = _picture(data)
    assert data.image is not None
    assert len(data.image) <= 200_000
    assert 256 <= picture.width < 800


async def test_a_broken_picture_is_refused(renderer: LocalDocumentRenderer, home: Path) -> None:
    path = home / "broken.png"
    path.write_bytes(os.urandom(200))

    error = await _refused(renderer.render(_ask(path)))

    assert error.code is ControlErrorCode.FAILED
    assert "깨졌거나" in error.detail


# ── 경로와 지키는 규칙 ────────────────────────────────────────


async def test_a_path_from_the_home_folder_is_understood(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    folder = home / "Documents"
    folder.mkdir()
    drawn_page("memo", size=(300, 300)).save(folder / "메모.png", format="PNG")

    data = await renderer.render(_ask("~/Documents/메모.png"))

    assert data.path == str(folder / "메모.png")


async def test_a_path_that_is_not_whole_is_refused(renderer: LocalDocumentRenderer) -> None:
    error = await _refused(renderer.render(_ask("Documents/memo.png")))

    assert error.code is ControlErrorCode.INVALID_ARGUMENTS


async def test_things_that_cannot_be_read_are_refused(
    renderer: LocalDocumentRenderer, home: Path
) -> None:
    (home / "folder.pdf").mkdir()
    (home / "report.docx").write_bytes(b"word")

    missing = await _refused(renderer.render(_ask(home / "none.pdf")))
    folder = await _refused(renderer.render(_ask(home / "folder.pdf")))
    other_kind = await _refused(renderer.render(_ask(home / "report.docx")))

    assert "찾을 수 없습니다" in missing.detail
    assert "폴더는 읽을 수 없습니다" in folder.detail
    assert "PDF와 그림 파일" in other_kind.detail


async def test_a_file_that_is_too_big_is_not_opened(home: Path) -> None:
    path = home / "big.pdf"
    path.write_bytes(text_pdf([_FIRST_PAGE]) + b" " * (3 * 1024 * 1024))
    renderer = LocalDocumentRenderer(home=home, max_file_bytes=2 * 1024 * 1024)

    error = await _refused(renderer.render(_ask(path)))

    assert "너무 커서" in error.detail
    assert "2MB까지" in error.detail


# ── 글 다듬기 ─────────────────────────────────────────────────


def test_page_text_is_tidied_and_cut_when_long() -> None:
    tidy, was_cut = clean_page_text("  첫 줄\r\n둘째 줄\x00￾\r셋째 줄  ")
    long_text, long_cut = clean_page_text("가" * (DOCUMENT_PAGE_TEXT_MAX_CHARACTERS + 5))

    assert (tidy, was_cut) == ("첫 줄\n둘째 줄\n셋째 줄", False)
    assert len(long_text) == DOCUMENT_PAGE_TEXT_MAX_CHARACTERS
    assert long_cut


def test_letters_are_counted_without_blanks() -> None:
    assert count_letters(" 가 나\n다\t") == 3
