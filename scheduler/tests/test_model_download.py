"""
@file test_model_download.py
@description 모델 파일 내려받기가 끊긴 데서 이어 받고, 거절과 끊김을 가려 알리는지 확인합니다.
@module scheduler.tests.test_model_download
"""

from pathlib import Path

import httpx
import pytest

from scheduler.jobs.model_import.download import DownloadError, HttpModelDownloader, part_key
from scheduler.jobs.ports import JobCancelledError
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_URL = "https://models.example/files/model.gguf"
_KEY = StorageKey("models", "m1/model.gguf")
_CONTENT = bytes(range(256)) * 40


class _Server:
    """받을 파일을 내주는 가짜 서버. 요청마다 정해 둔 만큼만 보내고 끊을 수 있습니다."""

    def __init__(self, *, cut_after: list[int | None] | None = None, ranges: bool = True) -> None:
        self.cut_after = list(cut_after or [])
        self.ranges = ranges
        self.requests: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        range_header = request.headers.get("range")
        self.requests.append(range_header)
        start = 0
        status = 200
        if range_header is not None and self.ranges:
            start = int(range_header.removeprefix("bytes=").removesuffix("-"))
            if start >= len(_CONTENT):
                return httpx.Response(416)
            status = 206

        body = _CONTENT[start:]
        cut = self.cut_after.pop(0) if self.cut_after else None
        headers = {"content-length": str(len(body))}
        if cut is not None:
            # 약속한 크기보다 적게 보내 끊긴 것처럼 만듭니다.
            return httpx.Response(status, headers=headers, stream=_Body(body[:cut], breaks=True))
        return httpx.Response(status, headers=headers, stream=_Body(body))


class _Body(httpx.AsyncByteStream):
    """조각으로 보내는 본문. 끊기게 하면 다 보낸 뒤 연결이 끊깁니다."""

    def __init__(self, data: bytes, *, breaks: bool = False) -> None:
        self._data = data
        self._breaks = breaks

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        for start in range(0, len(self._data), 1000):
            yield self._data[start : start + 1000]
        if self._breaks:
            raise httpx.ReadError("연결 끊김")


async def _no_sleep(_seconds: float) -> None:
    return None


def _downloader(
    storage: LocalFileStorage, server: object, *, retries: int = 3
) -> HttpModelDownloader:
    return HttpModelDownloader(
        storage,
        timeout_seconds=5,
        retries=retries,
        transport=httpx.MockTransport(server),  # type: ignore[arg-type]
        sleep=_no_sleep,
    )


async def test_file_is_downloaded_and_progress_reported(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    server = _Server()
    seen: list[tuple[int, int | None]] = []

    async def on_progress(received: int, total: int | None) -> None:
        seen.append((received, total))

    stored = await _downloader(storage, server).download(_URL, _KEY, on_progress=on_progress)

    assert stored.key == _KEY
    assert stored.size_bytes == len(_CONTENT)
    assert await storage.read_bytes(_KEY) == _CONTENT
    assert await storage.stat(part_key(_KEY)) is None
    assert seen[-1] == (len(_CONTENT), len(_CONTENT))
    assert server.requests == [None]


async def test_broken_download_resumes_from_where_it_stopped(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    server = _Server(cut_after=[3000, 2000, None])

    async def on_progress(_received: int, _total: int | None) -> None:
        return None

    stored = await _downloader(storage, server).download(_URL, _KEY, on_progress=on_progress)

    assert stored.size_bytes == len(_CONTENT)
    assert await storage.read_bytes(_KEY) == _CONTENT
    assert server.requests == [None, "bytes=3000-", "bytes=5000-"]


async def test_download_restarts_when_server_ignores_range(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    server = _Server(cut_after=[3000, None], ranges=False)

    async def on_progress(_received: int, _total: int | None) -> None:
        return None

    await _downloader(storage, server).download(_URL, _KEY, on_progress=on_progress)

    assert await storage.read_bytes(_KEY) == _CONTENT


async def test_already_complete_part_is_finished_without_refetching(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    await storage.write_bytes(part_key(_KEY), _CONTENT)
    server = _Server()

    async def on_progress(_received: int, _total: int | None) -> None:
        raise AssertionError("다시 받지 않아야 합니다")

    stored = await _downloader(storage, server).download(_URL, _KEY, on_progress=on_progress)

    assert stored.size_bytes == len(_CONTENT)
    assert server.requests == [f"bytes={len(_CONTENT)}-"]


async def test_retries_run_out_and_keep_the_part(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    server = _Server(cut_after=[100, 100, 100])
    downloader = _downloader(storage, server, retries=2)

    async def on_progress(_received: int, _total: int | None) -> None:
        return None

    with pytest.raises(DownloadError) as error:
        await downloader.download(_URL, _KEY, on_progress=on_progress)

    assert error.value.code == "download_failed"
    assert await storage.stat(_KEY) is None
    partial = await storage.stat(part_key(_KEY))
    assert partial is not None
    assert partial.size_bytes == 300

    await downloader.discard_partial(_KEY)
    assert await storage.stat(part_key(_KEY)) is None


async def test_refusal_is_not_retried(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(404)

    async def on_progress(_received: int, _total: int | None) -> None:
        return None

    with pytest.raises(DownloadError) as error:
        await _downloader(storage, handler).download(_URL, _KEY, on_progress=on_progress)

    assert error.value.code == "download_refused"
    assert error.value.status_code == 404
    assert len(calls) == 1


async def test_redirect_to_plain_http_is_refused(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"location": "http://cdn.example/model.gguf"})
        return httpx.Response(200, stream=_Body(_CONTENT))

    async def on_progress(_received: int, _total: int | None) -> None:
        return None

    with pytest.raises(DownloadError) as error:
        await _downloader(storage, handler).download(_URL, _KEY, on_progress=on_progress)

    assert error.value.code == "download_refused"
    assert await storage.stat(_KEY) is None
    assert await storage.stat(part_key(_KEY)) is None


async def test_cancel_during_download_stops_and_keeps_the_part(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    server = _Server()

    async def on_progress(_received: int, _total: int | None) -> None:
        raise JobCancelledError

    with pytest.raises(JobCancelledError):
        await _downloader(storage, server).download(_URL, _KEY, on_progress=on_progress)

    assert await storage.stat(_KEY) is None
    assert len(server.requests) == 1
