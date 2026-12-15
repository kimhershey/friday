"""
@file local_file_manager.py
@description PC 제어와 조회(HST-CTL-03) — 이 PC의 파일과 폴더를 찾고, 열고, 만들고, 옮기고, 복사하고, 지웁니다(PC-02).
@module agent.control.local_file_manager

지키는 것:
- 경로는 절대 경로이거나 `~`로 시작해야 합니다. 실제 위치로 푼 뒤에 다시 확인합니다(바로 가기로 돌아가는 길을 막음).
- 시스템 폴더와 사용자 폴더 자체는 바꾸지 않습니다. 등급 판정은 백엔드가 하지만 여기서 한 번 더 막습니다.
- 이미 있는 것을 덮어쓰지 않습니다.
- 지우기는 따로 말하지 않으면 휴지통으로 옮깁니다.

파일 작업은 연결을 붙잡지 않도록 다른 스레드에서 합니다. 그만두라는 요청이 오면 복사와 검색을 멈춥니다.
"""

import asyncio
import fnmatch
import os
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from send2trash import send2trash

from agent.control.ports import ControlError
from shared.domain.protected_paths import is_protected_path
from shared.protocol.host_control import (
    ControlErrorCode,
    FileChangeData,
    FileCreateArguments,
    FileDeleteArguments,
    FileEntry,
    FileInspectData,
    FileKind,
    FileSearchArguments,
    FileSearchData,
    FileTransferArguments,
)

type Opener = Callable[[Path], None]
type Trash = Callable[[Path], None]
type _Matcher = Callable[[str], bool]

# 검색 한 번에 쓰는 시간(초)과 들여다보는 폴더의 최대 수.
DEFAULT_SEARCH_SECONDS = 8.0
_MAX_SEARCHED_FOLDERS = 20_000
# 파일을 세는 데 쓰는 시간(초)과 세다 멈추는 수.
_COUNT_SECONDS = 2.0
_COUNT_CAP = 10_000
# 복사할 때 한 번에 읽는 크기.
_COPY_CHUNK_BYTES = 1024 * 1024
# 검색에서 들어가지 않는 폴더(소문자). 찾기 시작할 폴더로 직접 고르면 그 안은 찾습니다.
_SKIPPED_FOLDERS = frozenset(
    {
        "appdata",
        "library",
        "node_modules",
        "__pycache__",
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "system volume information",
    }
)
_HIDDEN_PREFIXES = (".", "$")
_HOME_MARK = "~"
_SEPARATORS = ("/", "\\")
_WILDCARDS = ("*", "?")

_NOT_ABSOLUTE = "경로는 드라이브나 사용자 폴더(~)부터 적은 전체 경로여야 합니다: {path}"
_MISSING = "찾을 수 없습니다: {path}"
_NOT_FOLDER = "폴더가 없습니다: {path}"
_EXISTS = "같은 이름이 이미 있어 하지 않았습니다: {path}"
_NO_SUCH_FOLDER = (
    "옮길 자리 {path}가 없어 하지 않았습니다. 그 폴더 안에 두려면 먼저 폴더를 만드세요. "
    "이름을 바꾸려는 것이면 확장자까지 적으세요."
)
_PROTECTED = "시스템 폴더나 사용자 폴더 자체는 바꾸지 않습니다: {path}"
_SAME_PLACE = "원래 자리와 새 자리가 같습니다: {path}"
_INSIDE_ITSELF = "폴더를 자기 안으로 옮기거나 복사할 수 없습니다: {path}"
_DENIED = "권한이 없거나 다른 프로그램이 쓰고 있어 하지 못했습니다: {path}"
_OS_ERROR = "파일 작업을 하지 못했습니다: {reason}"
_PARTIAL = "일부를 처리하지 못했습니다(처리하지 못한 것 {count}개)."
_NO_OPENER = "파일을 여는 프로그램을 찾지 못했습니다."
_STOPPED = "그만두라는 요청을 받아 멈췄습니다."


class _StoppedError(Exception):
    """그만두라는 요청을 받아 작업을 멈출 때 스레드 안에서 올립니다."""


def _fail(detail: str) -> ControlError:
    return ControlError(ControlErrorCode.FAILED, detail)


def open_with_default_program(path: Path) -> None:
    """
    파일이나 폴더를 운영체제의 기본 프로그램으로 엽니다. 여는 프로그램이 끝나기를 기다리지 않습니다.

    @param path: 열 것의 절대 경로
    @raises OSError: 열지 못했을 때
    """
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - 셸을 거치지 않고 Windows의 연결 프로그램으로 엽니다.
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        executable = shutil.which(command)
        if executable is None:
            raise OSError(_NO_OPENER)
        subprocess.Popen(  # noqa: S603 - 실행 파일은 고정이고 인자는 경로 하나입니다.
            [executable, str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def move_to_trash(path: Path) -> None:
    """
    파일이나 폴더를 휴지통으로 옮깁니다.

    @param path: 지울 것의 절대 경로
    @raises OSError: 옮기지 못했을 때
    """
    send2trash(str(path))


def expand_user_path(text: str, home: Path) -> Path:
    """
    받은 경로의 `~`를 사용자 폴더로 바꾸고, 전체 경로인지 확인합니다. 파일을 다루는 구현이 함께 씁니다.

    @param text: 받은 경로
    @param home: 사용자 폴더
    @returns: 정리한 절대 경로(바로 가기는 풀지 않음)
    @raises ControlError: 전체 경로가 아닐 때
    """
    cleaned = text.strip()
    is_home = cleaned == _HOME_MARK
    if is_home or cleaned.startswith(tuple(_HOME_MARK + mark for mark in _SEPARATORS)):
        cleaned = str(home) + cleaned[len(_HOME_MARK) :]
    path = Path(os.path.normpath(cleaned))
    if not path.is_absolute():
        raise ControlError(ControlErrorCode.INVALID_ARGUMENTS, _NOT_ABSOLUTE.format(path=text))
    return path


def _fold(text: str) -> str:
    """이름을 견주기 좋게 고칩니다(한글 자모 합치기, 대소문자 무시)."""
    return unicodedata.normalize("NFC", text).casefold()


def _matcher(query: str) -> _Matcher:
    """찾는 말로 이름을 가리는 함수를 만듭니다. `*`나 `?`가 있으면 모양으로, 없으면 낱말이 모두 들었는지 봅니다."""
    folded = _fold(query.strip())
    if any(mark in folded for mark in _WILDCARDS):
        return lambda name: fnmatch.fnmatchcase(_fold(name), folded)
    words = folded.split()
    return lambda name: all(word in _fold(name) for word in words)


def _is_skipped(name: str) -> bool:
    return name.startswith(_HIDDEN_PREFIXES) or name.casefold() in _SKIPPED_FOLDERS


def _is_wanted(kind: FileKind, is_folder: bool) -> bool:
    if kind is FileKind.ANY:
        return True
    return is_folder == (kind is FileKind.FOLDER)


def _exists(path: Path) -> bool:
    """경로에 무엇이 있는지 봅니다. 끊어진 바로 가기도 있는 것으로 칩니다."""
    return path.exists(follow_symlinks=False)


def _is_real_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _is_same(first: Path, second: Path) -> bool:
    """두 경로가 같은 것을 가리키는지 봅니다(Windows에서 대소문자만 다른 이름 등)."""
    try:
        return first.samefile(second)
    except OSError:
        return False


def _is_case_rename(source: Path, destination: Path) -> bool:
    """같은 폴더에서 이름의 대소문자만 바꾸는 것인지 봅니다."""
    is_same_folder = source.parent == destination.parent
    differs_in_case_only = (
        source.name != destination.name and source.name.casefold() == destination.name.casefold()
    )
    return is_same_folder and differs_in_case_only


class LocalFileManager:
    """이 PC의 파일 시스템을 다루는 구현. Windows, Linux, macOS에서 같게 돕니다."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        opener: Opener = open_with_default_program,
        trash: Trash = move_to_trash,
        search_seconds: float = DEFAULT_SEARCH_SECONDS,
    ) -> None:
        """
        @param home: 사용자 폴더. 비우면 운영체제가 알려 주는 곳
        @param opener: 파일이나 폴더를 여는 함수
        @param trash: 휴지통으로 옮기는 함수
        @param search_seconds: 검색 한 번에 쓰는 시간(초)
        """
        self._home = (home or Path.home()).resolve()
        self._opener = opener
        self._trash = trash
        self._search_seconds = search_seconds

    async def search(self, arguments: FileSearchArguments) -> FileSearchData:
        """이름으로 파일과 폴더를 찾습니다. 얕은 폴더의 것부터 내줍니다."""
        return await self._in_thread(lambda stop: self._search(arguments, stop))

    async def inspect(self, path: str) -> FileInspectData:
        """경로가 가리키는 것이 있는지, 폴더인지, 파일이 몇 개인지 알아봅니다."""
        return await self._in_thread(lambda stop: self._inspect(path, stop))

    async def open(self, path: str) -> FileChangeData:
        """파일이나 폴더를 기본 프로그램으로 엽니다."""
        return await self._in_thread(lambda _stop: self._open(path))

    async def create(self, arguments: FileCreateArguments) -> FileChangeData:
        """새 폴더나 글 파일을 만듭니다. 이미 있으면 만들지 않습니다."""
        return await self._in_thread(lambda _stop: self._create(arguments))

    async def move(self, arguments: FileTransferArguments) -> FileChangeData:
        """파일이나 폴더를 옮기거나 이름을 바꿉니다."""
        return await self._in_thread(lambda stop: self._move(arguments, stop))

    async def copy(self, arguments: FileTransferArguments) -> FileChangeData:
        """파일이나 폴더를 복사합니다."""
        return await self._in_thread(lambda stop: self._copy(arguments, stop))

    async def delete(self, arguments: FileDeleteArguments) -> FileChangeData:
        """파일이나 폴더를 휴지통으로 옮기거나 영구히 지웁니다."""
        return await self._in_thread(lambda stop: self._delete(arguments, stop))

    # ── 스레드로 보내기와 오류 옮기기 ─────────────────────────────

    async def _in_thread[ResultT](self, work: Callable[[threading.Event], ResultT]) -> ResultT:
        """작업을 다른 스레드에서 합니다. 기다리다 그만두게 되면 스레드에도 멈추라고 알립니다."""
        stop = threading.Event()
        try:
            return await asyncio.to_thread(self._guarded, work, stop)
        except asyncio.CancelledError:
            stop.set()
            raise

    def _guarded[ResultT](
        self, work: Callable[[threading.Event], ResultT], stop: threading.Event
    ) -> ResultT:
        """작업을 하고, 파일 시스템의 오류를 사람이 읽는 까닭으로 옮깁니다."""
        try:
            return work(stop)
        except _StoppedError as error:
            raise ControlError(ControlErrorCode.CANCELLED, _STOPPED) from error
        except shutil.Error as error:
            failures = error.args[0] if error.args else []
            count = len(failures) if isinstance(failures, list) else 1
            raise _fail(_PARTIAL.format(count=count)) from error
        except FileNotFoundError as error:
            raise _fail(_MISSING.format(path=error.filename or "")) from error
        except PermissionError as error:
            raise _fail(_DENIED.format(path=error.filename or "")) from error
        except OSError as error:
            reason = error.strerror or str(error) or type(error).__name__
            raise _fail(_OS_ERROR.format(reason=reason)) from error

    # ── 경로 풀기와 지키기 ─────────────────────────────────────

    def _expand(self, text: str) -> Path:
        """`~`를 사용자 폴더로 바꾸고, 전체 경로인지 확인합니다."""
        return expand_user_path(text, self._home)

    def _locate(self, text: str) -> Path:
        """
        경로를 실제 위치로 풉니다. 마지막 이름은 풀지 않아, 바로 가기 자체를 옮기거나 지울 수 있습니다.

        @param text: 받은 경로
        @returns: 놓인 폴더를 실제 위치로 푼 절대 경로
        """
        path = self._expand(text)
        if not path.name:
            return path.resolve()
        return path.parent.resolve() / path.name

    def _guard(self, path: Path) -> None:
        """바꾸면 안 되는 곳이면 거부합니다(시스템 폴더, 사용자 폴더 자체와 그 위)."""
        holds_home = self._home == path or self._home.is_relative_to(path)
        if holds_home or is_protected_path(str(path)):
            raise _fail(_PROTECTED.format(path=path))

    def _guard_new_parents(self, path: Path) -> None:
        """새로 만들어질 윗폴더 가운데 지키는 곳이 있으면 거부합니다."""
        for parent in path.parents:
            if parent.exists():
                return
            self._guard(parent)

    def _existing(self, text: str) -> Path:
        """경로를 풀고, 있는지 확인합니다."""
        path = self._locate(text)
        if not _exists(path):
            raise _fail(_MISSING.format(path=path))
        return path

    def _destination(self, source: Path, text: str, *, allow_rename_in_place: bool) -> Path:
        """
        옮기거나 복사할 새 자리를 정합니다.

        이미 있는 폴더를 가리키면 그 안에 같은 이름으로 둡니다. 덮어쓰지 않습니다.

        @param source: 원래 경로
        @param text: 받은 새 경로
        @param allow_rename_in_place: 대소문자만 다른 이름으로 바꾸는 것을 받아들일지(옮기기만)
        @returns: 결과가 놓일 절대 경로
        """
        wants_inside = text.rstrip().endswith(_SEPARATORS)
        destination = self._locate(text)
        is_folder = destination.is_dir()
        is_itself = _is_same(source, destination)
        if wants_inside and not is_folder:
            raise _fail(_NOT_FOLDER.format(path=destination))

        # 1) 이미 있는 폴더면 그 안에 둡니다. 폴더가 바로 가기일 수 있어 실제 위치로 풉니다.
        if is_folder and not is_itself:
            destination = destination.resolve() / source.name
            is_itself = _is_same(source, destination)
        self._guard(destination)

        # 2) 확장자가 있는 파일을 확장자 없는 없는 이름으로 보내면 폴더로 보낸 것으로 봅니다.
        #    그대로 하면 "archive"처럼 확장자 없는 파일이 생기므로 하지 않고 까닭을 알립니다.
        is_new_name = not is_folder and not _exists(destination)
        drops_suffix = source.is_file() and bool(source.suffix) and not destination.suffix
        if is_new_name and drops_suffix:
            raise _fail(_NO_SUCH_FOLDER.format(path=destination))

        # 3) 같은 자리, 자기 안, 없는 폴더, 이미 있는 이름은 하지 않습니다.
        #    같은 것을 가리켜도 대소문자만 바꾸는 이름 변경이 아니면(하드 링크 등) 이미 있는 이름입니다.
        is_case_rename = is_itself and _is_case_rename(source, destination)
        if is_itself and destination == source:
            raise _fail(_SAME_PLACE.format(path=destination))
        if is_itself and not (allow_rename_in_place and is_case_rename):
            raise _fail(_EXISTS.format(path=destination))
        if _is_real_folder(source) and destination.is_relative_to(source):
            raise _fail(_INSIDE_ITSELF.format(path=destination))
        if not destination.parent.is_dir():
            raise _fail(_NOT_FOLDER.format(path=destination.parent))
        if _exists(destination) and not is_itself:
            raise _fail(_EXISTS.format(path=destination))
        return destination

    # ── 세기와 복사 ───────────────────────────────────────────

    def _count_files(self, path: Path, stop: threading.Event) -> tuple[int, bool]:
        """
        파일의 수를 셉니다. 폴더면 그 안의 파일을 모두 세고, 많거나 오래 걸리면 세다 멈춥니다.

        @returns: (센 수, 세다 멈췄는지)
        """
        if not _is_real_folder(path):
            return 1, False
        deadline = time.monotonic() + _COUNT_SECONDS
        count = 0
        for _folder, _folders, files in os.walk(path):
            if stop.is_set():
                raise _StoppedError
            count += len(files)
            if count >= _COUNT_CAP or time.monotonic() > deadline:
                return count, True
        return count, False

    @staticmethod
    def _copier(stop: threading.Event) -> Callable[[str, str], str]:
        """파일 하나를 조각조각 복사하는 함수를 만듭니다. 조각마다 그만두라는 요청을 봅니다."""

        def copy_file(source: str, destination: str) -> str:
            with Path(source).open("rb") as reader, Path(destination).open("xb") as writer:
                while chunk := reader.read(_COPY_CHUNK_BYTES):
                    if stop.is_set():
                        raise _StoppedError
                    writer.write(chunk)
            shutil.copystat(source, destination)
            return destination

        return copy_file

    @staticmethod
    def _discard(path: Path) -> None:
        """하다 만 결과를 치웁니다. 새로 만들던 것만 넘겨야 합니다."""
        if _is_real_folder(path):
            shutil.rmtree(path, ignore_errors=True)
            return
        path.unlink(missing_ok=True)

    # ── 명령별 작업(스레드 안) ──────────────────────────────────

    def _search(self, arguments: FileSearchArguments, stop: threading.Event) -> FileSearchData:
        root = self._home
        if arguments.root is not None:
            root = self._expand(arguments.root).resolve()
        if not root.is_dir():
            raise _fail(_NOT_FOLDER.format(path=root))

        matches = _matcher(arguments.query)
        deadline = time.monotonic() + self._search_seconds
        items: list[FileEntry] = []
        folders: deque[str] = deque([str(root)])
        searched = 0
        # 얕은 폴더부터 한 층씩 들여다봅니다.
        while folders:
            if stop.is_set():
                raise _StoppedError
            if searched >= _MAX_SEARCHED_FOLDERS or time.monotonic() > deadline:
                return FileSearchData(root=str(root), items=items, is_truncated=True)
            searched += 1
            try:
                with os.scandir(folders.popleft()) as scanned:
                    entries = sorted(scanned, key=lambda entry: entry.name.casefold())
            except OSError:
                continue
            for entry in entries:
                try:
                    is_folder = entry.is_dir(follow_symlinks=False)
                    status = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if is_folder and not _is_skipped(entry.name):
                    folders.append(entry.path)
                if not _is_wanted(arguments.kind, is_folder) or not matches(entry.name):
                    continue
                if len(items) >= arguments.limit:
                    return FileSearchData(root=str(root), items=items, is_truncated=True)
                items.append(
                    FileEntry(
                        path=entry.path,
                        is_folder=is_folder,
                        size_bytes=0 if is_folder else status.st_size,
                        modified_at=datetime.fromtimestamp(status.st_mtime, tz=UTC),
                    )
                )
        return FileSearchData(root=str(root), items=items)

    def _inspect(self, text: str, stop: threading.Event) -> FileInspectData:
        path = self._locate(text)
        if not _exists(path):
            return FileInspectData(path=str(path), exists=False)
        if not _is_real_folder(path):
            size = path.lstat().st_size
            return FileInspectData(path=str(path), exists=True, file_count=1, size_bytes=size)
        count, is_capped = self._count_files(path, stop)
        return FileInspectData(
            path=str(path), exists=True, is_folder=True, file_count=count, is_count_capped=is_capped
        )

    def _open(self, text: str) -> FileChangeData:
        path = self._existing(text)
        self._opener(path)
        return FileChangeData(path=str(path))

    def _create(self, arguments: FileCreateArguments) -> FileChangeData:
        path = self._locate(arguments.path)
        self._guard(path)
        self._guard_new_parents(path)
        if _exists(path):
            raise _fail(_EXISTS.format(path=path))

        if arguments.is_folder:
            path.mkdir(parents=True)
            return FileChangeData(path=str(path))
        # 글은 받은 그대로 UTF-8로 씁니다. 그 사이에 같은 이름이 생겼으면 덮어쓰지 않고 실패합니다.
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="") as writer:
            writer.write(arguments.text)
        return FileChangeData(path=str(path), file_count=1)

    def _move(self, arguments: FileTransferArguments, stop: threading.Event) -> FileChangeData:
        source = self._existing(arguments.source)
        self._guard(source)
        destination = self._destination(source, arguments.destination, allow_rename_in_place=True)
        count, _capped = self._count_files(source, stop)

        # 대소문자만 바꾸는 이름 변경은 같은 것을 가리키므로 바로 바꿉니다.
        if _is_same(source, destination):
            source.rename(destination)
            return FileChangeData(path=str(destination), file_count=count)
        try:
            shutil.move(str(source), str(destination), copy_function=self._copier(stop))
        except _StoppedError:
            # 다른 드라이브로 복사하다 멈춘 것입니다. 원래 것은 그대로이므로 새로 만들던 쪽만 치웁니다.
            self._discard(destination)
            raise
        return FileChangeData(path=str(destination), file_count=count)

    def _copy(self, arguments: FileTransferArguments, stop: threading.Event) -> FileChangeData:
        source = self._existing(arguments.source)
        destination = self._destination(source, arguments.destination, allow_rename_in_place=False)
        count, _capped = self._count_files(source, stop)
        copy_file = self._copier(stop)
        try:
            if source.is_dir():
                shutil.copytree(source, destination, symlinks=True, copy_function=copy_file)
            else:
                copy_file(str(source), str(destination))
        except _StoppedError:
            self._discard(destination)
            raise
        return FileChangeData(path=str(destination), file_count=count)

    def _delete(self, arguments: FileDeleteArguments, stop: threading.Event) -> FileChangeData:
        path = self._existing(arguments.path)
        self._guard(path)
        count, _capped = self._count_files(path, stop)

        if not arguments.permanent:
            self._trash(path)
        elif _is_real_folder(path):
            shutil.rmtree(path)
        else:
            path.unlink()
        return FileChangeData(path=str(path), file_count=count)
