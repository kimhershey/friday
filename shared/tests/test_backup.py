"""
@file test_backup.py
@description 백업의 주기 셈, 백업 파일의 이름과 설명서, zip 쓰기와 꺼내기, 저장소의 훑기를 확인합니다(NF-19).
@module shared.tests.test_backup
"""

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from shared.backup.archive import (
    BackupArchiveError,
    SourceFile,
    extract_database,
    extract_storage_file,
    file_sha256,
    read_manifest,
    write_archive,
)
from shared.backup.postgres_dumper import parse_tool_major
from shared.domain.backup import (
    MANIFEST_FILE,
    BackupSchedule,
    InvalidManifestError,
    backup_created_at,
    backup_file_key,
    is_backup_due,
    latest_due_point,
    parse_manifest,
    parse_schedule,
)
from shared.storage.keys import InvalidStorageKeyError, StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_SEOUL = ZoneInfo("Asia/Seoul")
_CREATED_AT = datetime(2026, 12, 4, 18, 0, 5, tzinfo=UTC)


def _local(day: int, hour: int, minute: int = 0) -> datetime:
    """2026년 12월의 서울 시각. 6일이 일요일입니다."""
    return datetime(2026, 12, day, hour, minute, tzinfo=_SEOUL)


# ── 주기 ──────────────────────────────────────────────────


def test_daily_point_is_today_once_the_hour_has_passed() -> None:
    assert latest_due_point(BackupSchedule.DAILY, _local(4, 9), 3) == _local(4, 3)


def test_daily_point_is_yesterday_before_the_hour() -> None:
    assert latest_due_point(BackupSchedule.DAILY, _local(4, 2, 59), 3) == _local(3, 3)


def test_weekly_point_is_the_last_sunday() -> None:
    last_sunday = datetime(2026, 11, 29, 3, tzinfo=_SEOUL)

    assert latest_due_point(BackupSchedule.WEEKLY, _local(4, 9), 3) == last_sunday
    assert latest_due_point(BackupSchedule.WEEKLY, _local(6, 2), 3) == last_sunday
    assert latest_due_point(BackupSchedule.WEEKLY, _local(6, 3), 3) == _local(6, 3)


def test_backup_is_due_when_there_is_none_yet() -> None:
    assert is_backup_due(BackupSchedule.DAILY, last_backup_at=None, now_local=_local(4, 1), hour=3)


def test_backup_is_not_due_when_one_was_made_after_the_point() -> None:
    last = _local(4, 3, 1).astimezone(UTC)

    assert not is_backup_due(
        BackupSchedule.DAILY, last_backup_at=last, now_local=_local(4, 23), hour=3
    )


def test_a_missed_backup_is_due_after_the_pc_comes_back() -> None:
    # 2일 새벽에 백업한 뒤 PC가 꺼져 있다가 4일 낮에 켜졌습니다.
    last = _local(2, 3, 1).astimezone(UTC)

    assert is_backup_due(BackupSchedule.DAILY, last_backup_at=last, now_local=_local(4, 13), hour=3)


def test_weekly_backup_waits_for_sunday() -> None:
    last = datetime(2026, 11, 29, 3, 1, tzinfo=_SEOUL).astimezone(UTC)

    assert not is_backup_due(
        BackupSchedule.WEEKLY, last_backup_at=last, now_local=_local(5, 23), hour=3
    )
    assert is_backup_due(BackupSchedule.WEEKLY, last_backup_at=last, now_local=_local(6, 3), hour=3)


def test_backup_is_never_due_when_turned_off() -> None:
    assert not is_backup_due(
        BackupSchedule.OFF, last_backup_at=None, now_local=_local(4, 9), hour=3
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("daily", BackupSchedule.DAILY),
        ("weekly", BackupSchedule.WEEKLY),
        ("off", BackupSchedule.OFF),
        (None, BackupSchedule.DAILY),
        ("hourly", BackupSchedule.DAILY),
    ],
)
def test_unknown_schedule_falls_back_to_the_default(value: object, expected: object) -> None:
    assert parse_schedule(value) is expected


# ── 이름과 설명서 ─────────────────────────────────────────


def test_file_name_carries_the_time_it_was_made() -> None:
    key = backup_file_key(_CREATED_AT)

    assert str(key) == "backups/friday-backup-20261204-180005.zip"
    assert backup_created_at(key.name) == _CREATED_AT


def test_file_name_carries_local_time_when_a_timezone_is_given() -> None:
    key = backup_file_key(_CREATED_AT, "Asia/Seoul")

    # 한국 시각(UTC+9)으로 적고 차이를 붙입니다. 읽으면 같은 순간(UTC)이 나옵니다.
    assert str(key) == "backups/friday-backup-20261205-030005_E0900.zip"
    assert backup_created_at(key.name) == _CREATED_AT
    west = backup_file_key(_CREATED_AT, "America/New_York")
    assert str(west) == "backups/friday-backup-20261204-130005_W0500.zip"
    assert backup_created_at(west.name) == _CREATED_AT


@pytest.mark.parametrize(
    "name",
    ["before-restore-20261204-180005.dump", "friday-backup-20261340-180005.zip", "notes.txt"],
)
def test_other_files_are_not_backups(name: str) -> None:
    assert backup_created_at(name) is None


def test_manifest_rejects_other_formats() -> None:
    with pytest.raises(InvalidManifestError):
        parse_manifest({"format": "something-else", "version": 1})
    with pytest.raises(InvalidManifestError):
        parse_manifest({"format": "friday-backup", "version": 99})
    with pytest.raises(InvalidManifestError):
        parse_manifest([])


def test_manifest_rejects_keys_that_leave_the_storage() -> None:
    data = {
        "format": "friday-backup",
        "version": 1,
        "created_at": _CREATED_AT.isoformat(),
        "database": {"file": "database.dump", "sha256": "0" * 64, "revisions": []},
        "storage": [{"key": "samples/../../secret.txt", "size_bytes": 1, "sha256": "0" * 64}],
    }

    with pytest.raises(InvalidManifestError):
        parse_manifest(data)


# ── zip 쓰기와 꺼내기 ─────────────────────────────────────


def _make_archive(tmp_path: Path) -> Path:
    dump = tmp_path / "database.dump"
    dump.write_bytes(b"dump-bytes")
    sample = tmp_path / "sample.jsonl"
    sample.write_text('{"text": "안녕"}\n', encoding="utf-8")
    gone = tmp_path / "gone.jsonl"
    target = tmp_path / "backup.zip"
    write_archive(
        target,
        database_dump=dump,
        files=[
            SourceFile(key="samples/2026/sample.jsonl", path=sample),
            # 모으는 사이에 지워진 파일은 건너뜁니다.
            SourceFile(key="samples/2026/gone.jsonl", path=gone),
        ],
        revisions=["feedback_0004", "settings_0001"],
        created_at=_CREATED_AT,
    )
    return target


def test_archive_round_trip(tmp_path: Path) -> None:
    archive = _make_archive(tmp_path)

    manifest = read_manifest(archive)

    assert manifest.created_at == _CREATED_AT
    assert manifest.revisions == ("feedback_0004", "settings_0001")
    assert [item.key for item in manifest.files] == ["samples/2026/sample.jsonl"]
    dump_out = tmp_path / "out" / "database.dump"
    extract_database(archive, manifest, dump_out)
    assert dump_out.read_bytes() == b"dump-bytes"
    file_out = tmp_path / "out" / "sample.jsonl"
    extract_storage_file(archive, manifest.files[0], file_out)
    assert file_sha256(file_out) == manifest.files[0].sha256


def test_changed_content_is_caught_by_the_checksum(tmp_path: Path) -> None:
    archive = _make_archive(tmp_path)
    manifest = read_manifest(archive)
    # 설명서는 그대로 두고 DB를 떠 낸 파일만 바꿔 넣습니다.
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(tampered, "w") as output:
        for name in source.namelist():
            content = b"other-bytes" if name == "database.dump" else source.read(name)
            output.writestr(name, content)

    target = tmp_path / "out.dump"
    with pytest.raises(BackupArchiveError):
        extract_database(tampered, manifest, target)
    assert not target.exists()


def test_a_file_that_is_not_a_backup_is_rejected(tmp_path: Path) -> None:
    not_zip = tmp_path / "notes.zip"
    not_zip.write_text("그냥 글", encoding="utf-8")
    other_zip = tmp_path / "other.zip"
    with zipfile.ZipFile(other_zip, "w") as archive:
        archive.writestr(MANIFEST_FILE, json.dumps({"format": "other"}))

    with pytest.raises(BackupArchiveError):
        read_manifest(not_zip)
    with pytest.raises(BackupArchiveError):
        read_manifest(other_zip)


# ── 저장소의 훑기 ─────────────────────────────────────────


async def test_storage_lists_the_files_of_one_kind(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    await storage.write_bytes(StorageKey("samples", "b/two.jsonl"), b"22")
    await storage.write_bytes(StorageKey("samples", "a/one.jsonl"), b"1")
    await storage.write_bytes(StorageKey("models", "m1/model.gguf"), b"model")
    # 저장 키의 규칙에 맞지 않는 파일은 프라이데이가 둔 것이 아닙니다.
    (tmp_path / "samples" / ".hidden").write_bytes(b"x")

    listed = await storage.list_objects("samples")

    assert [str(item.key) for item in listed] == ["samples/a/one.jsonl", "samples/b/two.jsonl"]
    assert [item.size_bytes for item in listed] == [1, 2]
    assert await storage.list_objects("exports") == []
    with pytest.raises(InvalidStorageKeyError):
        await storage.list_objects("unknown")


def test_tool_version_is_read_from_the_program_output() -> None:
    assert parse_tool_major("pg_dump (PostgreSQL) 16.11 (Ubuntu 16.11-0ubuntu0.24.04.1)") == 16
    assert parse_tool_major("pg_restore (PostgreSQL) 18beta1") == 18
    assert parse_tool_major("command not found") is None
