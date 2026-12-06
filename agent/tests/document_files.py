"""
@file document_files.py
@description 시험에 쓰는 작은 PDF와 그림 파일을 만듭니다(VI-03). 글 층이 있는 PDF는 손으로 적어 만듭니다.
@module agent.tests.document_files
"""

import io
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageDraw

_PAGE_BOX = "[0 0 595 842]"
# 쪽의 객체 번호는 4번부터 두 개씩 씁니다(쪽, 그 쪽의 내용).
_FIRST_PAGE_OBJECT = 4


def text_pdf(pages: Sequence[Sequence[str]]) -> bytes:
    """
    글 층이 있는 PDF를 만듭니다. 글은 영문과 숫자만 씁니다(기본 글꼴에는 한글이 없음).

    @param pages: 쪽마다의 줄
    @returns: PDF 파일의 바이트
    """
    # 1) 객체를 차례로 만듭니다: 목록, 쪽 묶음, 글꼴, 쪽과 내용.
    kids = " ".join(f"{_FIRST_PAGE_OBJECT + 2 * index} 0 R" for index in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for index, lines in enumerate(pages):
        shown = " ".join(f"({line}) Tj T*" for line in lines)
        content = f"BT /F1 14 Tf 72 760 Td 18 TL {shown} ET"
        content_object = _FIRST_PAGE_OBJECT + 2 * index + 1
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox {_PAGE_BOX} "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_object} 0 R >>"
        )
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")

    # 2) 객체의 자리를 적어 가며 파일로 묶습니다.
    body = io.BytesIO()
    body.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, text in enumerate(objects, start=1):
        offsets.append(body.tell())
        body.write(f"{number} 0 obj\n{text}\nendobj\n".encode("ascii"))
    table_offset = body.tell()
    body.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        body.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table_offset}\n%%EOF\n"
    )
    body.write(trailer.encode("ascii"))
    return body.getvalue()


def drawn_page(label: str, *, size: tuple[int, int] = (850, 1100)) -> Image.Image:
    """
    흰 종이에 글 한 줄을 그린 그림을 만듭니다(스캔한 쪽의 대역).

    @param label: 그릴 글(영문과 숫자)
    @param size: 그림의 크기(화소)
    """
    page = Image.new("RGB", size, (255, 255, 255))
    ImageDraw.Draw(page).text((60, 60), label, fill=(0, 0, 0))
    return page


def write_scanned_pdf(path: Path, labels: Sequence[str]) -> None:
    """
    글 층이 없이 쪽마다 그림만 든 PDF를 만듭니다(스캔한 문서의 대역).

    @param path: 만들 파일의 경로
    @param labels: 쪽마다 그릴 글
    """
    first, *rest = [drawn_page(label) for label in labels]
    first.save(path, format="PDF", save_all=True, append_images=rest)
