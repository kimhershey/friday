"""
@file download.py
@description 설치 파일 만들기 — 함께 담을 프로그램을 내려받아 체크섬을 확인하고, zip이나 tar에서 필요한 파일만 꺼냅니다.
@module deploy.package.download
"""

import hashlib
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import httpx

from deploy.package.components import Component

_CHUNK_BYTES = 1024 * 1024
_TIMEOUT_SECONDS = 60.0


class PackageBuildError(Exception):
    """설치 파일을 만들다가 이어 갈 수 없을 때의 오류."""


def sha256_of(path: Path) -> str:
    """
    파일의 SHA-256을 셉니다.

    @param path: 파일의 위치
    @returns: 16진수 글
    """
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(component: Component, cache_dir: Path) -> Path:
    """
    프로그램의 묶음을 내려받고 체크섬을 확인합니다. 이미 받아 둔 것이 맞으면 다시 받지 않습니다.

    @param component: 받을 프로그램
    @param cache_dir: 받은 파일을 두는 폴더
    @returns: 받은 파일의 위치
    @raises PackageBuildError: 받지 못했거나 체크섬이 다를 때
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / component.file_name
    if target.is_file() and sha256_of(target) == component.sha256:
        return target

    # 1) 내려받습니다. 받다 만 파일이 남지 않게 다른 이름으로 받아서 옮깁니다.
    partial = target.with_name(f"{target.name}.part")
    try:
        with (
            httpx.stream(
                "GET", component.url, follow_redirects=True, timeout=_TIMEOUT_SECONDS
            ) as response,
            partial.open("wb") as stream,
        ):
            response.raise_for_status()
            for chunk in response.iter_bytes(_CHUNK_BYTES):
                stream.write(chunk)
    except httpx.HTTPError as error:
        partial.unlink(missing_ok=True)
        raise PackageBuildError(f"{component.name}을 받지 못했습니다: {error}") from error

    # 2) 적어 둔 체크섬과 견줍니다. 다르면 담지 않습니다.
    actual = sha256_of(partial)
    if actual != component.sha256:
        partial.unlink(missing_ok=True)
        raise PackageBuildError(
            f"{component.name}의 체크섬이 다릅니다.\n  적어 둔 값: {component.sha256}\n  받은 파일: {actual}"
        )
    partial.replace(target)
    return target


def extract(
    archive: Path,
    destination: Path,
    *,
    choose: Callable[[PurePosixPath], PurePosixPath | None],
) -> int:
    """
    zip에서 고른 파일만 꺼냅니다.

    @param archive: zip 파일
    @param destination: 꺼낸 파일을 둘 폴더
    @param choose: zip 안의 위치를 받아, 둘 곳(destination 기준)을 주는 함수. 꺼내지 않을 파일은 None
    @returns: 꺼낸 파일의 수
    @raises PackageBuildError: 폴더 밖을 가리키는 위치가 있을 때
    """
    count = 0
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            if member.is_dir():
                continue
            relative = choose(PurePosixPath(member.filename))
            if relative is None:
                continue
            target = (root / Path(*relative.parts)).resolve()
            if not target.is_relative_to(root):
                raise PackageBuildError(
                    f"zip 안에 폴더 밖을 가리키는 파일이 있습니다: {member.filename}"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, target.open("wb") as stream:
                while chunk := source.read(_CHUNK_BYTES):
                    stream.write(chunk)
            count += 1
    return count


def extract_tar(
    archive: Path,
    destination: Path,
    *,
    choose: Callable[[PurePosixPath], PurePosixPath | None],
) -> int:
    """
    tar 묶음(.tar.bz2 등)에서 고른 파일만 꺼냅니다. 보통 파일만 꺼내고, 연결(링크)과 장치 파일은 건너뜁니다.

    @param archive: tar 파일
    @param destination: 꺼낸 파일을 둘 폴더
    @param choose: 묶음 안의 위치를 받아, 둘 곳(destination 기준)을 주는 함수. 꺼내지 않을 파일은 None
    @returns: 꺼낸 파일의 수
    @raises PackageBuildError: 폴더 밖을 가리키는 위치가 있거나 묶음을 읽지 못했을 때
    """
    count = 0
    root = destination.resolve()
    try:
        with tarfile.open(archive) as bundle:
            for member in bundle:
                if not member.isfile():
                    continue
                relative = choose(PurePosixPath(member.name))
                if relative is None:
                    continue
                target = (root / Path(*relative.parts)).resolve()
                if not target.is_relative_to(root):
                    raise PackageBuildError(
                        f"tar 안에 폴더 밖을 가리키는 파일이 있습니다: {member.name}"
                    )
                source = bundle.extractfile(member)
                if source is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with source, target.open("wb") as stream:
                    while chunk := source.read(_CHUNK_BYTES):
                        stream.write(chunk)
                count += 1
    except tarfile.TarError as error:
        raise PackageBuildError(f"묶음을 읽지 못했습니다: {archive.name}: {error}") from error
    return count
