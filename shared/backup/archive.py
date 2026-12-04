"""
@file archive.py
@description 백업(CMN-BAK-02) — 백업 파일(zip 하나)을 쓰고, 읽고, 풀어 내는 일입니다(NF-19).
@module shared.backup.archive

파일 다루기만 하고 DB나 Data Storage는 알지 못합니다. 디스크를 오래 쓰는 일이라 부르는 쪽이
스레드로 돌립니다. 푸는 쪽은 설명서에 적힌 이름만 꺼내고 체크섬을 확인합니다.
"""

import hashlib
import json
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from shared.domain.backup import (
    DATABASE_FILE,
    MANIFEST_FILE,
    STORAGE_PREFIX,
    BackupManifest,
    InvalidManifestError,
    ManifestFile,
    parse_manifest,
)

_CHUNK_BYTES = 1024 * 1024


class BackupArchiveError(Exception):
    """백업 파일이 깨졌거나 설명서와 내용이 다를 때의 오류."""


@dataclass(frozen=True)
class SourceFile:
    """
    백업에 넣을 Data Storage의 파일 하나.

    @param key: 저장 키
    @param path: 지금 이 PC에서의 위치
    """

    key: str
    path: Path


def file_sha256(path: Path) -> str:
    """파일 내용의 체크섬을 셈합니다."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def write_archive(
    target: Path,
    *,
    database_dump: Path,
    files: Sequence[SourceFile],
    revisions: Sequence[str],
    created_at: datetime,
) -> BackupManifest:
    """
    백업 파일을 만듭니다.

    @param target: 만들 zip 파일의 위치
    @param database_dump: DB를 떠 낸 파일
    @param files: 함께 넣을 Data Storage의 파일들
    @param revisions: 지금 DB에 적용된 변경 이력의 끝들
    @param created_at: 만든 시각(UTC)
    @returns: 함께 적은 설명서
    """
    entries: list[ManifestFile] = []
    with zipfile.ZipFile(target, "w", allowZip64=True) as archive:
        # 1) DB를 떠 낸 파일은 이미 압축돼 있어 그대로 넣습니다.
        archive.write(database_dump, DATABASE_FILE, compress_type=zipfile.ZIP_STORED)

        # 2) Data Storage의 파일을 넣고 체크섬을 적어 둡니다. 그사이 지워진 파일은 건너뜁니다.
        for source in files:
            if not source.path.is_file():
                continue
            archive.write(
                source.path, f"{STORAGE_PREFIX}{source.key}", compress_type=zipfile.ZIP_DEFLATED
            )
            entries.append(
                ManifestFile(
                    key=source.key,
                    size_bytes=source.path.stat().st_size,
                    sha256=file_sha256(source.path),
                )
            )

        # 3) 설명서를 마지막에 적습니다.
        manifest = BackupManifest(
            created_at=created_at,
            database_sha256=file_sha256(database_dump),
            revisions=tuple(revisions),
            files=tuple(entries),
        )
        text = json.dumps(manifest.to_json(), ensure_ascii=False, indent=2)
        archive.writestr(MANIFEST_FILE, text, compress_type=zipfile.ZIP_DEFLATED)
    return manifest


def read_manifest(source: Path) -> BackupManifest:
    """
    백업 파일의 설명서를 읽습니다.

    @param source: 백업 파일의 위치
    @raises BackupArchiveError: zip이 아니거나 설명서를 읽을 수 없을 때
    """
    try:
        with zipfile.ZipFile(source) as archive:
            data = json.loads(archive.read(MANIFEST_FILE).decode("utf-8"))
        return parse_manifest(data)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        if isinstance(error, InvalidManifestError):
            raise BackupArchiveError(str(error)) from error
        raise BackupArchiveError("백업 파일을 읽을 수 없습니다") from error


def _extract_member(archive: zipfile.ZipFile, name: str, target: Path, sha256: str) -> None:
    """zip 안의 파일 하나를 꺼내고 체크섬을 확인합니다."""
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with archive.open(name) as source, target.open("wb") as output:
            while chunk := source.read(_CHUNK_BYTES):
                digest.update(chunk)
                output.write(chunk)
    except KeyError as error:
        raise BackupArchiveError(f"백업 파일에 없는 항목입니다: {name}") from error
    if digest.hexdigest() != sha256:
        target.unlink(missing_ok=True)
        raise BackupArchiveError(f"백업 파일의 내용이 설명서와 다릅니다: {name}")


def extract_database(source: Path, manifest: BackupManifest, target: Path) -> None:
    """
    백업 파일에서 DB를 떠 낸 파일을 꺼냅니다.

    @param source: 백업 파일의 위치
    @param manifest: 읽어 둔 설명서
    @param target: 꺼내 둘 위치
    @raises BackupArchiveError: 항목이 없거나 체크섬이 다를 때
    """
    with zipfile.ZipFile(source) as archive:
        _extract_member(archive, DATABASE_FILE, target, manifest.database_sha256)


def extract_storage_file(source: Path, item: ManifestFile, target: Path) -> None:
    """
    백업 파일에서 Data Storage의 파일 하나를 꺼냅니다.

    @param source: 백업 파일의 위치
    @param item: 설명서의 파일 항목
    @param target: 꺼내 둘 위치
    @raises BackupArchiveError: 항목이 없거나 체크섬이 다를 때
    """
    with zipfile.ZipFile(source) as archive:
        _extract_member(archive, f"{STORAGE_PREFIX}{item.key}", target, item.sha256)
