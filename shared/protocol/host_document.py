"""
@file host_document.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 이 PC의 그림 파일과 PDF를 한 쪽씩 그림과 글로 꺼내게 하는 메시지입니다(IF-03, VI-03).
@module shared.protocol.host_document

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
한 번에 한 쪽만 주고받습니다. 여러 쪽은 백엔드가 쪽마다 다시 부릅니다.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field

from shared.protocol.host_control import PATH_MAX_CHARACTERS

# 명령 이름.
COMMAND_DOCUMENT_RENDER = "document.render"

# 그림 한 장의 최대 크기(바이트). 호스트 에이전트는 이보다 크면 더 줄여서 보냅니다.
DOCUMENT_IMAGE_MAX_BYTES = 6 * 1024 * 1024
# 한 쪽에서 싣는 글의 최대 글자 수.
DOCUMENT_PAGE_TEXT_MAX_CHARACTERS = 20_000
# 받는 쪽 번호의 가장 큰 값.
DOCUMENT_MAX_PAGE = 100_000

_Pixels = Annotated[int, Field(ge=1, le=16384)]
_PageNumber = Annotated[int, Field(ge=1, le=DOCUMENT_MAX_PAGE)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DocumentKind(StrEnum):
    """읽을 파일의 종류."""

    # 그림 파일(사진, 스캔한 그림). 여러 장이 든 TIFF는 장마다 한 쪽으로 칩니다.
    IMAGE = "image"
    PDF = "pdf"


class DocumentRenderArguments(_Message):
    """
    @param path: 읽을 파일의 경로(전체 경로이거나 `~`로 시작)
    @param page: 꺼낼 쪽(1부터)
    @param max_long_side: 그림의 긴 변이 이 화소 수를 넘지 않게 줄입니다.
    @param skip_image_text_characters: 그 쪽에 든 글(PDF의 글 층)의 글자 수가 이 값 이상이면 그림을 싣지 않습니다.
        0이면 늘 그림을 싣습니다.
    """

    path: Annotated[str, Field(min_length=1, max_length=PATH_MAX_CHARACTERS)]
    page: _PageNumber = 1
    max_long_side: Annotated[int, Field(ge=256, le=4096)] = 1600
    skip_image_text_characters: Annotated[int, Field(ge=0, le=100_000)] = 0


class DocumentRenderData(_Message):
    """
    @param path: 읽은 파일의 절대 경로
    @param kind: 파일의 종류
    @param page: 꺼낸 쪽(1부터)
    @param page_count: 전체 쪽수
    @param text: 그 쪽에 든 글(PDF의 글 층). 없으면 빈 글. 그림 파일은 늘 빈 글입니다.
    @param text_cut: 글이 길어 잘랐는지
    @param image: 그 쪽의 PNG 그림. 글이 충분해 싣지 않았으면 None
    @param image_width: 그림의 너비(화소). 그림이 없으면 None
    @param image_height: 그림의 높이(화소). 그림이 없으면 None
    """

    path: str
    kind: DocumentKind
    page: _PageNumber
    page_count: _PageNumber
    text: Annotated[str, Field(max_length=DOCUMENT_PAGE_TEXT_MAX_CHARACTERS)] = ""
    text_cut: bool = False
    image: (
        Annotated[Base64Bytes, Field(min_length=1, max_length=DOCUMENT_IMAGE_MAX_BYTES)] | None
    ) = None
    image_width: _Pixels | None = None
    image_height: _Pixels | None = None
