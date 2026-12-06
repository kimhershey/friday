"""
@file document_renderer.py
@description PC 제어와 조회(HST-CTL-03) — 이 PC의 그림 파일과 PDF를 한 쪽씩 그림과 글로 꺼냅니다(VI-03).
@module agent.control.document_renderer

지키는 것:
- 경로는 절대 경로이거나 `~`로 시작해야 합니다(파일을 다루는 구현과 같은 규칙).
- 파일을 읽기만 합니다. 바꾸거나 다른 곳에 베껴 두지 않습니다.
- 한 번에 한 쪽만 꺼냅니다. 그림은 정해 준 크기로 줄이고, 그래도 크면 더 줄입니다.

PDF는 PDFium(pypdfium2)으로, 그림 파일은 Pillow로 읽습니다. PDFium은 여러 스레드에서 함께 쓸 수 없어
한 번에 하나씩만 읽습니다.
"""

import asyncio
import io
import threading
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

from agent.control.local_file_manager import expand_user_path
from agent.control.ports import ControlError
from shared.protocol.host_control import ControlErrorCode
from shared.protocol.host_document import (
    DOCUMENT_IMAGE_MAX_BYTES,
    DOCUMENT_PAGE_TEXT_MAX_CHARACTERS,
    DocumentKind,
    DocumentRenderArguments,
    DocumentRenderData,
)
from shared.protocol.host_screen import pack_image

# 읽는 파일의 최대 크기(바이트). 이보다 크면 읽지 않습니다.
DEFAULT_MAX_FILE_BYTES = 300 * 1024 * 1024
# 읽는 그림 파일의 확장자(소문자).
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"})
PDF_SUFFIX = ".pdf"
# 여러 장이 들 수 있는 그림 파일. 장마다 한 쪽으로 칩니다(움직이는 그림은 첫 장만 봅니다).
_PAGED_IMAGE_SUFFIXES = frozenset({".tif", ".tiff"})
# PDF의 길이 단위(포인트)는 1인치에 72입니다. 이보다 촘촘하게는 그리지 않습니다(1인치에 300점).
_POINTS_PER_INCH = 72.0
_MAX_DOTS_PER_INCH = 300.0
# 그림이 너무 크면 긴 변을 이 비율로 줄여 다시 묶습니다. 이보다 작게는 줄이지 않습니다.
_SHRINK_STEP = 0.8
_MIN_LONG_SIDE = 256
_WHITE = (255, 255, 255)
_BYTES_PER_MEGABYTE = 1024 * 1024
# PDFium이 알려 주는 오류 번호: 암호가 걸려 있거나 암호가 틀림.
_PDF_ERROR_PASSWORD = 4
# 글 층에서 빼는 글자(쓰이지 않는 자리 표시).
_DROPPED_CHARACTERS = str.maketrans("", "", "\x00￾￿")

_MISSING = "찾을 수 없습니다: {path}"
_IS_FOLDER = "폴더는 읽을 수 없습니다. 파일을 골라야 합니다: {path}"
_UNSUPPORTED = "읽을 수 있는 것은 PDF와 그림 파일(PNG, JPG, BMP, GIF, WEBP, TIFF)입니다: {path}"
_TOO_BIG = "파일이 너무 커서 읽지 않았습니다({size}MB, {limit}MB까지 읽음): {path}"
_NO_PAGE = "이 파일은 {count}쪽까지 있습니다. {page}쪽은 없습니다."
_LOCKED = "암호가 걸린 PDF는 읽을 수 없습니다: {path}"
_BROKEN = "파일이 깨졌거나 알 수 없는 형식이라 읽지 못했습니다: {path}"
_DENIED = "권한이 없거나 다른 프로그램이 쓰고 있어 읽지 못했습니다: {path}"


def _fail(detail: str) -> ControlError:
    return ControlError(ControlErrorCode.FAILED, detail)


def clean_page_text(text: str) -> tuple[str, bool]:
    """
    PDF의 글 층에서 꺼낸 글을 다듬습니다(줄바꿈 맞추기, 쓰이지 않는 글자 빼기, 길면 자르기).

    @param text: 글 층에서 꺼낸 글
    @returns: 다듬은 글과, 길어서 잘랐는지
    """
    cleaned = text.translate(_DROPPED_CHARACTERS).replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) <= DOCUMENT_PAGE_TEXT_MAX_CHARACTERS:
        return cleaned, False
    return cleaned[:DOCUMENT_PAGE_TEXT_MAX_CHARACTERS], True


def count_letters(text: str) -> int:
    """글에서 빈칸과 줄바꿈을 뺀 글자 수를 셉니다."""
    return sum(1 for character in text if not character.isspace())


def _flatten(image: Image.Image) -> Image.Image:
    """그림을 RGB로 바꿉니다. 비치는 부분은 흰 바탕에 얹습니다(검게 바뀌어 글이 묻히지 않게)."""
    has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    if not has_alpha:
        return image.convert("RGB")
    layered = image.convert("RGBA")
    canvas = Image.new("RGB", layered.size, _WHITE)
    canvas.paste(layered, mask=layered.getchannel("A"))
    return canvas


def _encode_png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class LocalDocumentRenderer:
    """이 PC의 그림 파일과 PDF를 한 쪽씩 꺼내는 구현. Windows, Linux, macOS에서 같게 돕니다."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        image_max_bytes: int = DOCUMENT_IMAGE_MAX_BYTES,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ) -> None:
        """
        @param home: 사용자 폴더. 비우면 운영체제가 알려 주는 곳
        @param image_max_bytes: 그림 한 장의 최대 크기(바이트)
        @param max_file_bytes: 읽는 파일의 최대 크기(바이트)
        """
        self._home = (home or Path.home()).resolve()
        self._image_max_bytes = image_max_bytes
        self._max_file_bytes = max_file_bytes
        # 기다리던 쪽이 그만둬도 스레드는 끝까지 돌므로, 스레드 안에서 차례를 지킵니다.
        self._turn = threading.Lock()

    async def render(self, arguments: DocumentRenderArguments) -> DocumentRenderData:
        """
        파일의 한 쪽을 그림과 글로 꺼냅니다.

        @raises ControlError: 파일이 없거나, 읽을 수 없는 종류이거나, 그 쪽이 없을 때
        """
        return await asyncio.to_thread(self._render_in_turn, arguments)

    # ── 차례 지키기와 오류 옮기기 ─────────────────────────────

    def _render_in_turn(self, arguments: DocumentRenderArguments) -> DocumentRenderData:
        """한 번에 하나씩 읽고, 파일 시스템과 라이브러리의 오류를 사람이 읽는 까닭으로 옮깁니다."""
        path = self._file(arguments.path)
        try:
            with self._turn:
                return self._render(path, arguments)
        except PermissionError as error:
            raise _fail(_DENIED.format(path=path)) from error
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            # Pillow는 알 수 없는 그림과 깨진 그림을 OSError와 ValueError로 알립니다.
            raise _fail(_BROKEN.format(path=path)) from error

    def _file(self, text: str) -> Path:
        """
        경로를 실제 위치로 풀고, 읽을 수 있는 파일인지 확인합니다.

        @param text: 받은 경로
        @returns: 파일의 절대 경로
        """
        path = expand_user_path(text, self._home).resolve()
        if not path.exists():
            raise _fail(_MISSING.format(path=path))
        if path.is_dir():
            raise _fail(_IS_FOLDER.format(path=path))
        suffix = path.suffix.casefold()
        if suffix != PDF_SUFFIX and suffix not in IMAGE_SUFFIXES:
            raise _fail(_UNSUPPORTED.format(path=path))
        size = path.stat().st_size
        if size > self._max_file_bytes:
            megabytes = size // _BYTES_PER_MEGABYTE
            limit = self._max_file_bytes // _BYTES_PER_MEGABYTE
            raise _fail(_TOO_BIG.format(size=megabytes, limit=limit, path=path))
        return path

    def _render(self, path: Path, arguments: DocumentRenderArguments) -> DocumentRenderData:
        if path.suffix.casefold() == PDF_SUFFIX:
            return self._render_pdf(path, arguments)
        return self._render_image(path, arguments)

    # ── PDF ───────────────────────────────────────────────────

    def _render_pdf(self, path: Path, arguments: DocumentRenderArguments) -> DocumentRenderData:
        """PDF의 한 쪽에서 글 층을 꺼내고, 글이 모자라면 그 쪽을 그림으로 그립니다."""
        try:
            document = pdfium.PdfDocument(path)
        except pdfium.PdfiumError as error:
            is_locked = getattr(error, "err_code", None) == _PDF_ERROR_PASSWORD
            detail = _LOCKED if is_locked else _BROKEN
            raise _fail(detail.format(path=path)) from error

        try:
            # 1) 그 쪽이 있는지 봅니다.
            page_count = len(document)
            if arguments.page > page_count:
                raise _fail(_NO_PAGE.format(count=page_count, page=arguments.page))
            page = document[arguments.page - 1]

            # 2) 글 층을 꺼냅니다.
            text_page = page.get_textpage()
            text, text_cut = clean_page_text(str(text_page.get_text_bounded()))
            text_page.close()

            # 3) 글이 충분하면 그림은 싣지 않습니다.
            threshold = arguments.skip_image_text_characters
            has_enough_text = threshold > 0 and count_letters(text) >= threshold
            picture: Image.Image | None = None
            if not has_enough_text:
                picture = self._draw_page(page, arguments.max_long_side)
            page.close()
        except pdfium.PdfiumError as error:
            raise _fail(_BROKEN.format(path=path)) from error
        finally:
            document.close()

        return self._data(
            path=path,
            kind=DocumentKind.PDF,
            page=arguments.page,
            page_count=page_count,
            text=text,
            text_cut=text_cut,
            picture=picture,
            long_side=arguments.max_long_side,
        )

    def _draw_page(self, page: pdfium.PdfPage, long_side: int) -> Image.Image:
        """PDF의 한 쪽을 긴 변이 정해 준 크기가 되게 그립니다. 종이보다 지나치게 촘촘하게는 그리지 않습니다."""
        width, height = page.get_size()
        longest = max(float(width), float(height), 1.0)
        scale = min(long_side / longest, _MAX_DOTS_PER_INCH / _POINTS_PER_INCH)
        bitmap = page.render(scale=scale)
        picture: Image.Image = bitmap.to_pil().convert("RGB")
        bitmap.close()
        return picture

    # ── 그림 파일 ─────────────────────────────────────────────

    def _render_image(self, path: Path, arguments: DocumentRenderArguments) -> DocumentRenderData:
        """그림 파일의 한 장을 꺼냅니다. 사진에 적힌 방향대로 돌려 놓습니다."""
        with Image.open(path) as opened:
            # 1) 그 장이 있는지 봅니다.
            is_paged = path.suffix.casefold() in _PAGED_IMAGE_SUFFIXES
            page_count = int(getattr(opened, "n_frames", 1)) if is_paged else 1
            if arguments.page > page_count:
                raise _fail(_NO_PAGE.format(count=page_count, page=arguments.page))
            opened.seek(arguments.page - 1)

            # 2) 방향을 바로잡고 색을 맞춥니다.
            picture = _flatten(ImageOps.exif_transpose(opened))

        return self._data(
            path=path,
            kind=DocumentKind.IMAGE,
            page=arguments.page,
            page_count=page_count,
            text="",
            text_cut=False,
            picture=picture,
            long_side=arguments.max_long_side,
        )

    # ── 결과 묶기 ─────────────────────────────────────────────

    def _pack(self, picture: Image.Image, long_side: int) -> tuple[bytes, Image.Image]:
        """그림을 정해 준 크기로 줄여 PNG로 묶습니다. 그래도 크면 더 줄입니다."""
        while True:
            small = picture.copy()
            small.thumbnail((long_side, long_side), Image.Resampling.LANCZOS)
            encoded = _encode_png(small)
            if len(encoded) <= self._image_max_bytes or long_side <= _MIN_LONG_SIDE:
                return encoded, small
            long_side = max(_MIN_LONG_SIDE, int(long_side * _SHRINK_STEP))

    def _data(
        self,
        *,
        path: Path,
        kind: DocumentKind,
        page: int,
        page_count: int,
        text: str,
        text_cut: bool,
        picture: Image.Image | None,
        long_side: int,
    ) -> DocumentRenderData:
        """꺼낸 한 쪽을 결과 메시지로 묶습니다."""
        if picture is None:
            return DocumentRenderData(
                path=str(path),
                kind=kind,
                page=page,
                page_count=page_count,
                text=text,
                text_cut=text_cut,
            )
        encoded, small = self._pack(picture, long_side)
        return DocumentRenderData(
            path=str(path),
            kind=kind,
            page=page,
            page_count=page_count,
            text=text,
            text_cut=text_cut,
            image=pack_image(encoded),
            image_width=small.width,
            image_height=small.height,
        )
