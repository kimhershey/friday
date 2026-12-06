"""
@file document_service.py
@description service 계층(SVC-BLT-08) — 호스트 에이전트에 이 PC의 그림 파일과 PDF를 한 쪽씩 꺼내게 하고, 글이 없는 쪽은 시각 모델에 보여 적힌 글을 옮겨 받습니다(VI-03).
@module backend.app.services.document_service

내장 도구는 호스트 에이전트와 추론 엔진에 직접 닿지 않고 이 서비스를 거칩니다.
PDF에 글 층이 있으면 그 글을 그대로 쓰고(틀릴 일이 없고 빠름), 없으면 그 쪽의 그림을 주 대화 자리의 모델에 보입니다.
쪽의 그림은 Data Storage에 두지 않습니다(사용자의 문서를 다른 곳에 베껴 두지 않음).
"""

import base64
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PureWindowsPath

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.services.slot_runtime_service import SlotEmptyError, SlotRuntimeService
from harness.engines.errors import EngineError
from harness.loop.document_reader import DocumentReader
from shared.config.settings import DocumentSettings
from shared.protocol.host_document import (
    COMMAND_DOCUMENT_RENDER,
    DocumentKind,
    DocumentRenderArguments,
    DocumentRenderData,
)

logger = logging.getLogger(__name__)

# 문서를 읽는 모델이 꽂힌 자리.
DOCUMENT_MODEL_SLOT = "chat_main"

# 메시지의 그림 조각과 그림의 주소를 잇는 이름. 그림을 저장하지는 않습니다.
_PAGE_KEY = "documents/page.png"
_DATA_URL_PREFIX = "data:image/png;base64,"
# 새 쪽을 시작해도 되는 시간은 한 번 전체에 주는 시간의 이만큼입니다.
_START_SHARE = 0.5

_RENDER_FAILED = "파일을 읽지 못했습니다. {detail}"
_NO_MODEL = (
    "이 쪽은 글이 그림으로만 들어 있는데 그림을 읽을 모델이 꽂혀 있지 않습니다. "
    "모델 창에서 주 대화 자리에 그림을 받는 모델을 꽂아야 합니다."
)
_MODEL_UNKNOWN = "이 쪽은 글이 그림으로만 들어 있는데 모델의 배정을 읽지 못해 읽을 수 없습니다."
_MODEL_CANNOT_SEE = (
    "이 쪽은 글이 그림으로만 들어 있는데 지금 꽂힌 모델({model})은 그림을 받지 못합니다. "
    "그림을 받는 모델을 주 대화 자리에 꽂아야 합니다."
)
_MODEL_FAILED = "쪽의 그림을 꺼냈지만 모델이 읽어 주지 못했습니다."


class DocumentError(Exception):
    """파일을 꺼내거나 읽지 못했을 때의 오류. 글은 모델과 사용자에게 그대로 전합니다."""

    def __init__(self, detail: str) -> None:
        """
        @param detail: 사람이 읽는 까닭
        """
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class DocumentPage:
    """
    읽은 한 쪽.

    @param number: 쪽(1부터)
    @param text: 그 쪽의 글. 글이 없으면 빈 글
    @param by_model: 모델이 그림을 보고 옮겨 적은 글인지(틀린 글자가 있을 수 있음)
    @param is_cut: 길어서 잘랐는지
    """

    number: int
    text: str
    by_model: bool
    is_cut: bool = False


@dataclass(frozen=True)
class DocumentReading:
    """
    파일을 읽은 결과.

    @param path: 읽은 파일의 절대 경로
    @param kind: 파일의 종류
    @param page_count: 전체 쪽수
    @param pages: 읽은 쪽(차례대로)
    @param next_page: 이어서 읽을 쪽. 끝까지 읽었으면 None
    @param stopped_because: 끝까지 읽지 않고 멈춘 까닭이 따로 있으면 그 글. 없으면 None
    """

    path: str
    kind: DocumentKind
    page_count: int
    pages: tuple[DocumentPage, ...]
    next_page: int | None
    stopped_because: str | None = None

    @property
    def name(self) -> str:
        """파일의 이름."""
        return file_name(self.path)


@dataclass(frozen=True)
class _Sight:
    """
    그림을 읽을 모델의 지금 사정.

    @param reader: 그림을 읽어 줄 호출. 읽을 수 없으면 None
    @param blind_reason: 읽을 수 없는 까닭. 읽을 수 있으면 빈 글
    """

    reader: DocumentReader | None
    blind_reason: str = ""


def file_name(path: str) -> str:
    """
    경로에서 파일의 이름만 떼어 냅니다. 구분 글자가 `\\`여도 `/`여도 맞게 뗍니다.

    @param path: 파일의 절대 경로
    """
    return PureWindowsPath(path).name


class DocumentService:
    """이 PC의 그림 파일과 PDF에서 글을 읽는 서비스."""

    def __init__(
        self,
        *,
        host: HostControlService,
        slots: SlotRuntimeService,
        settings: DocumentSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param slots: 자리별 실행 구성을 내주는 서비스
        @param settings: 그림 파일과 PDF 읽기의 한도
        @param clock: 흐른 시간을 재는 시계(초)
        """
        self._host = host
        self._slots = slots
        self._settings = settings
        self._clock = clock

    # ── 그림을 읽을 모델 ──────────────────────────────────────

    async def _sight(self) -> _Sight:
        """그림을 읽을 모델이 있는지 봅니다. 없어도 글 층이 있는 PDF는 읽을 수 있어 오류로 올리지 않습니다."""
        try:
            runtime = await self._slots.get(DOCUMENT_MODEL_SLOT)
        except SlotEmptyError:
            return _Sight(reader=None, blind_reason=_NO_MODEL)
        except Exception:
            logger.warning("문서를 읽을 모델의 배정을 읽지 못했습니다", exc_info=True)
            return _Sight(reader=None, blind_reason=_MODEL_UNKNOWN)
        reader = runtime.document_reader
        if not reader.can_see:
            reason = _MODEL_CANNOT_SEE.format(model=runtime.model_name)
            return _Sight(reader=None, blind_reason=reason)
        return _Sight(reader=reader)

    # ── 한 쪽 ─────────────────────────────────────────────────

    async def _render(self, path: str, page: int, long_side: int) -> DocumentRenderData:
        """
        호스트 에이전트에 한 쪽을 꺼내게 합니다.

        @raises DocumentError: 호스트 에이전트가 없거나 꺼내지 못했을 때
        """
        arguments = DocumentRenderArguments(
            path=path,
            page=page,
            max_long_side=long_side,
            skip_image_text_characters=self._settings.text_layer_min_characters,
        )
        try:
            return await self._host.run(
                COMMAND_DOCUMENT_RENDER,
                arguments,
                DocumentRenderData,
                timeout_seconds=self._settings.render_timeout_seconds,
            )
        except HostControlError as error:
            raise DocumentError(_RENDER_FAILED.format(detail=error.detail)) from error

    async def _read_page(
        self, data: DocumentRenderData, sight: _Sight, question: str | None
    ) -> DocumentPage:
        """
        꺼낸 한 쪽에서 글을 얻습니다. 글 층이 충분하면 그 글을, 아니면 모델이 그림에서 옮겨 적은 글을 씁니다.

        @raises DocumentError: 그림을 읽어야 하는데 읽을 모델이 없거나 모델이 답하지 못했을 때
        """
        # 1) 그림이 실리지 않았으면 글 층이 충분한 쪽입니다.
        if data.image is None:
            return DocumentPage(
                number=data.page, text=data.text, by_model=False, is_cut=data.text_cut
            )

        # 2) 그림을 읽을 모델이 없으면, 조금이라도 든 글이 있을 때만 그 글을 씁니다.
        if sight.reader is None:
            if data.text:
                return DocumentPage(
                    number=data.page, text=data.text, by_model=False, is_cut=data.text_cut
                )
            raise DocumentError(sight.blind_reason)

        # 3) 그림을 모델에 보여 옮겨 적게 합니다.
        image_url = _DATA_URL_PREFIX + base64.b64encode(data.image).decode("ascii")
        try:
            text = await sight.reader.read(
                storage_key=_PAGE_KEY,
                image_url=image_url,
                name=file_name(data.path),
                page=data.page,
                page_count=data.page_count,
                question=question,
            )
        except EngineError as error:
            logger.warning("문서를 읽는 모델이 답하지 못했습니다: %s", type(error).__name__)
            raise DocumentError(_MODEL_FAILED) from error
        return DocumentPage(number=data.page, text=text, by_model=True)

    # ── 여러 쪽 ───────────────────────────────────────────────

    async def read(
        self, path: str, *, first_page: int = 1, question: str | None = None
    ) -> DocumentReading:
        """
        파일을 정해 둔 쪽수, 글자 수, 시간까지 읽습니다.

        @param path: 읽을 파일의 경로(전체 경로이거나 `~`로 시작)
        @param first_page: 읽기 시작할 쪽(1부터)
        @param question: 사용자가 이 파일에 대해 물은 말. 그림을 읽는 모델에 함께 보입니다.
        @returns: 읽은 쪽들과 이어서 읽을 쪽
        @raises DocumentError: 첫 쪽부터 읽지 못했을 때. 도중에 못 읽으면 읽은 데까지 돌려줍니다.
        """
        started = self._clock()
        start_limit = self._settings.timeout_seconds * _START_SHARE
        sight = await self._sight()
        reader_long_side = sight.reader.long_side if sight.reader is not None else 0
        long_side = reader_long_side or self._settings.default_long_side

        pages: list[DocumentPage] = []
        room = self._settings.max_characters
        first: DocumentRenderData | None = None
        stopped_because: str | None = None
        number = first_page
        while True:
            # 1) 한 쪽을 꺼내 읽습니다. 첫 쪽부터 안 되면 오류로, 도중에 안 되면 읽은 데까지 돌려줍니다.
            try:
                data = await self._render(path, number, long_side)
                page = await self._read_page(data, sight, question)
            except DocumentError as error:
                if first is None:
                    raise
                stopped_because = error.detail
                break
            first = first or data

            # 2) 글자 수의 한도에 맞춥니다.
            if len(page.text) > room:
                page = DocumentPage(
                    number=page.number, text=page.text[:room], by_model=page.by_model, is_cut=True
                )
            pages.append(page)
            room -= len(page.text)
            number += 1

            # 3) 끝까지 읽었거나 한도에 닿으면 멈춥니다.
            is_finished = number > data.page_count
            is_full = len(pages) >= self._settings.pages_per_call or room <= 0
            is_late = self._clock() - started >= start_limit
            if is_finished or is_full or is_late:
                break

        next_page = number if number <= first.page_count else None
        return DocumentReading(
            path=first.path,
            kind=first.kind,
            page_count=first.page_count,
            pages=tuple(pages),
            next_page=next_page,
            stopped_because=stopped_because,
        )
