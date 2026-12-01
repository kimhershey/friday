"""
@file download.py
@description 모델 가져오기(SCH-JOBS) — 주소에서 모델 파일을 내려받아 Data Storage에 넣습니다.
@module scheduler.jobs.model_import.download

중간에 끊기면 받은 데까지 남겨 두고 이어서 받습니다. 주소는 기록에 남기지 않습니다
(주소에 서명 값이 들어 있을 수 있습니다, 규칙 8).
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Protocol

import httpx

from shared.ports.data_storage import DataStorage, StoredObject
from shared.storage.keys import StorageKey

logger = logging.getLogger(__name__)

_PART_SUFFIX = ".part"
_RETRY_BASE_SECONDS = 1.0
_RETRY_MAX_SECONDS = 30.0

# 받은 양과 전체 크기(모르면 None)를 알리는 함수.
DownloadProgress = Callable[[int, int | None], Awaitable[None]]


class DownloadError(Exception):
    """
    내려받기에 실패했을 때의 오류.

    @param code: 실패한 이유의 부호(download_refused, download_failed, download_incomplete)
    @param status_code: 서버가 답한 상태 코드. 연결하지 못했으면 None
    """

    def __init__(self, code: str, status_code: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


class ModelDownloader(Protocol):
    """주소에서 모델 파일을 받아 오는 약속."""

    async def download(
        self, url: str, key: StorageKey, *, on_progress: DownloadProgress
    ) -> StoredObject:
        """
        파일을 받아 저장 키에 넣습니다.

        @param url: 파일의 주소(https)
        @param key: 넣을 저장 키
        @param on_progress: 받은 양을 알리는 함수. 취소 요청이 있으면 여기서 멈춥니다.
        @returns 저장된 파일의 정보
        @raises DownloadError 받지 못했을 때
        """
        ...

    async def discard_partial(self, key: StorageKey) -> None:
        """
        받다 만 조각을 버립니다.

        @param key: 넣으려던 저장 키
        """
        ...


def part_key(key: StorageKey) -> StorageKey:
    """받는 중인 파일을 두는 저장 키."""
    return StorageKey(kind=key.kind, name=f"{key.name}{_PART_SUFFIX}")


class HttpModelDownloader(ModelDownloader):
    """
    HTTPS로 모델 파일을 받는 구현.

    @param storage: Data Storage 어댑터
    @param timeout_seconds: 연결과 조각 하나를 기다리는 시간
    @param retries: 끊겼을 때 다시 해 보는 횟수
    @param transport: 시험할 때 바꿔 끼우는 전송 계층
    @param sleep: 다시 해 보기 전에 기다리는 함수
    """

    def __init__(
        self,
        storage: DataStorage,
        *,
        timeout_seconds: float,
        retries: int,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._storage = storage
        self._timeout_seconds = timeout_seconds
        self._retries = retries
        self._transport = transport
        self._sleep = sleep

    async def discard_partial(self, key: StorageKey) -> None:
        await self._storage.delete(part_key(key))

    async def download(
        self, url: str, key: StorageKey, *, on_progress: DownloadProgress
    ) -> StoredObject:
        partial = part_key(key)
        timeout = httpx.Timeout(self._timeout_seconds, read=self._timeout_seconds)
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=True, transport=self._transport
        ) as client:
            attempt = 0
            while True:
                try:
                    await self._fetch(client, url, partial, on_progress)
                    break
                except (httpx.TransportError, _IncompleteError) as error:
                    # 끊긴 것은 받은 데서 이어 받습니다. 횟수를 다 쓰면 그만둡니다.
                    attempt += 1
                    if attempt > self._retries:
                        code = "download_incomplete"
                        if isinstance(error, httpx.TransportError):
                            code = "download_failed"
                        raise DownloadError(code) from error
                    delay = min(_RETRY_MAX_SECONDS, _RETRY_BASE_SECONDS * 2 ** (attempt - 1))
                    logger.warning(
                        "내려받기가 끊겼습니다(%s). %.0f초 뒤 이어 받습니다(%d/%d).",
                        error.__class__.__name__,
                        delay,
                        attempt,
                        self._retries,
                    )
                    await self._sleep(delay)

        # 다 받은 뒤에만 제 키로 옮깁니다.
        return await self._storage.move(partial, key)

    async def _fetch(
        self,
        client: httpx.AsyncClient,
        url: str,
        partial: StorageKey,
        on_progress: DownloadProgress,
    ) -> None:
        """한 번 요청해 받은 데 뒤를 이어 받습니다."""
        existing = await self._storage.stat(partial)
        offset = existing.size_bytes if existing is not None else 0
        # 받은 바이트 수가 파일의 위치와 같아야 이어 받을 수 있으므로 압축 없이 받습니다.
        headers = {"Accept-Encoding": "identity"}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"

        async with client.stream("GET", url, headers=headers) as response:
            # 다른 곳으로 넘겨졌더라도 끝까지 https여야 합니다.
            if response.url.scheme != "https":
                raise DownloadError("download_refused", response.status_code)

            # 이미 끝까지 받은 조각에 이어 받기를 청하면 서버가 범위 밖이라고 답합니다.
            if response.status_code == httpx.codes.REQUESTED_RANGE_NOT_SATISFIABLE and offset > 0:
                return
            if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
                raise _IncompleteError
            if response.status_code not in (httpx.codes.OK, httpx.codes.PARTIAL_CONTENT):
                raise DownloadError("download_refused", response.status_code)

            # 서버가 이어 받기를 받아 주지 않으면 처음부터 다시 받습니다.
            if response.status_code == httpx.codes.OK and offset > 0:
                await self._storage.delete(partial)
                offset = 0

            content_length = response.headers.get("content-length")
            total = offset + int(content_length) if content_length is not None else None
            stored = await self._storage.append_stream(
                partial,
                self._counted(response.aiter_raw(), offset, total, on_progress),
            )

        # 약속한 크기보다 적게 왔으면 끊긴 것입니다.
        if total is not None and stored.size_bytes < total:
            raise _IncompleteError

    @staticmethod
    async def _counted(
        chunks: AsyncIterator[bytes],
        offset: int,
        total: int | None,
        on_progress: DownloadProgress,
    ) -> AsyncIterator[bytes]:
        """조각을 그대로 넘기며 받은 양을 알립니다."""
        received = offset
        async for chunk in chunks:
            received += len(chunk)
            yield chunk
            await on_progress(received, total)


class _IncompleteError(Exception):
    """받다가 끊겼을 때의 안쪽 오류. 이어 받기로 넘어갑니다."""
