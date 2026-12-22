"""
@file backup.py
@description 공용 낱말(CMN) — 백업의 주기, 백업 파일의 이름과 설명서 형식, 백업할 때가 됐는지의 셈입니다(NF-19).
@module shared.domain.backup

백업 파일은 zip 하나입니다. 안에는 설명서(manifest.json), DB를 떠 낸 파일(database.dump),
Data Storage에서 사용자가 만든 파일(storage/<종류>/<이름>)이 들어 있습니다.
모델 파일은 다시 가져올 수 있어 넣지 않습니다.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from shared.storage.keys import StorageKey

SCHEDULE_SETTING_KEY = "backup.schedule"
# 사용자가 직접 시킨 백업 작업에 붙이는 표시. 주기에 따라 스스로 도는 백업에는 붙이지 않습니다.
# 끝났을 때 말로 알릴지를 가릅니다(AG-06).
REQUESTED_BY_USER_PAYLOAD_KEY = "requested_by_user"
BACKUP_KIND = "backups"
# 백업에 넣는 Data Storage의 종류. 사용자가 만든 것만 넣습니다.
BACKED_UP_STORAGE_KINDS: tuple[str, ...] = ("samples", "exports", "traces")

MANIFEST_FORMAT = "friday-backup"
MANIFEST_VERSION = 1
MANIFEST_FILE = "manifest.json"
DATABASE_FILE = "database.dump"
STORAGE_PREFIX = "storage/"

_FILE_PREFIX = "friday-backup-"
_FILE_SUFFIX = ".zip"
_STAMP_FORMAT = "%Y%m%d-%H%M%S"
# 시간대를 받아 만든 이름은 그곳의 시각 뒤에 UTC와의 차이가 붙습니다(UTC+9는 _E0900, UTC-5는 _W0500).
# 저장 키에는 더하기 표를 쓸 수 없어 동쪽(E)과 서쪽(W)으로 적습니다. 붙지 않은 옛 이름은 UTC입니다.
_LOCAL_STAMP_FORMAT = "%Y%m%d-%H%M%S%z"
_OFFSET_SIGNS = {"E": "+", "W": "-"}
_FILE_PATTERN = re.compile(r"^friday-backup-(\d{8}-\d{6})(?:_([EW])(\d{4}))?\.zip$")
_SUNDAY = 6


class BackupSchedule(StrEnum):
    """자동 백업의 주기."""

    DAILY = "daily"
    WEEKLY = "weekly"
    OFF = "off"


SCHEDULE_DEFAULT = BackupSchedule.DAILY


class BackupStep(StrEnum):
    """백업 작업의 단계."""

    DUMP = "dump"  # DB를 떠 내기
    COLLECT = "collect"  # 넣을 파일을 모으기
    WRITE = "write"  # 백업 파일을 쓰기
    PRUNE = "prune"  # 오래된 백업을 지우기


@dataclass(frozen=True)
class ManifestFile:
    """
    백업에 든 Data Storage의 파일 하나.

    @param key: 저장 키
    @param size_bytes: 크기(바이트)
    @param sha256: 내용의 체크섬
    """

    key: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class BackupManifest:
    """
    백업 파일의 설명서.

    @param created_at: 만든 시각(UTC)
    @param database_sha256: DB를 떠 낸 파일의 체크섬
    @param revisions: 만들 때 DB에 적용돼 있던 변경 이력의 끝들
    @param files: 함께 넣은 Data Storage의 파일들
    """

    created_at: datetime
    database_sha256: str
    revisions: tuple[str, ...]
    files: tuple[ManifestFile, ...]

    def to_json(self) -> dict[str, Any]:
        """설명서를 파일에 적을 꼴로 바꿉니다."""
        return {
            "format": MANIFEST_FORMAT,
            "version": MANIFEST_VERSION,
            "created_at": self.created_at.isoformat(),
            "database": {
                "file": DATABASE_FILE,
                "sha256": self.database_sha256,
                "revisions": list(self.revisions),
            },
            "storage": [
                {"key": item.key, "size_bytes": item.size_bytes, "sha256": item.sha256}
                for item in self.files
            ],
        }


class InvalidManifestError(ValueError):
    """백업 파일의 설명서를 읽을 수 없거나 이 버전이 모르는 형식일 때의 오류."""


def parse_manifest(data: object) -> BackupManifest:
    """
    파일에서 읽은 설명서를 풉니다.

    @param data: manifest.json을 읽은 값
    @returns: 검증된 설명서
    @raises InvalidManifestError: 형식이 맞지 않거나 더 새로운 버전일 때
    """
    if not isinstance(data, dict) or data.get("format") != MANIFEST_FORMAT:
        raise InvalidManifestError("프라이데이의 백업 파일이 아닙니다")
    if data.get("version") != MANIFEST_VERSION:
        raise InvalidManifestError(f"이 버전이 모르는 백업 형식입니다: {data.get('version')}")

    database = data.get("database")
    storage = data.get("storage")
    created_at = data.get("created_at")
    if not isinstance(database, dict) or not isinstance(storage, list):
        raise InvalidManifestError("백업 설명서에 빠진 항목이 있습니다")
    if not isinstance(created_at, str):
        raise InvalidManifestError("백업 설명서에 만든 시각이 없습니다")

    try:
        files = tuple(
            ManifestFile(
                key=str(StorageKey.parse(str(item["key"]))),
                size_bytes=int(item["size_bytes"]),
                sha256=str(item["sha256"]),
            )
            for item in storage
        )
        return BackupManifest(
            created_at=datetime.fromisoformat(created_at),
            database_sha256=str(database["sha256"]),
            revisions=tuple(str(revision) for revision in database.get("revisions", [])),
            files=files,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise InvalidManifestError("백업 설명서를 읽을 수 없습니다") from error


def backup_file_key(created_at: datetime, timezone: str | None = None) -> StorageKey:
    """
    백업 파일의 저장 키를 만듭니다.

    시간대를 주면 이름에 그곳의 시각을 적습니다. 사용자가 파일 이름만 보고 언제 만든 것인지 알 수 있습니다.

    @param created_at: 만든 시각(UTC)
    @param timezone: 사용자가 있는 곳의 시간대 이름. 주지 않으면 UTC로 적습니다.
    @returns: "backups/friday-backup-<날짜>-<시각>[_차이].zip" 꼴의 저장 키
    """
    stamp = created_at.strftime(_STAMP_FORMAT)
    if timezone is not None:
        local = created_at.astimezone(ZoneInfo(timezone))
        offset = local.strftime("%z")
        side = "W" if offset.startswith("-") else "E"
        stamp = f"{local.strftime(_STAMP_FORMAT)}_{side}{offset[1:5]}"
    return StorageKey(kind=BACKUP_KIND, name=f"{_FILE_PREFIX}{stamp}{_FILE_SUFFIX}")


def backup_created_at(name: str) -> datetime | None:
    """
    백업 파일의 이름에서 만든 시각을 읽습니다. 파일을 옮겨도 이름의 시각은 그대로입니다.

    @param name: 종류 안에서의 파일 이름
    @returns: 만든 시각(UTC). 백업 파일의 이름이 아니면 None
    """
    match = _FILE_PATTERN.fullmatch(name)
    if match is None:
        return None
    try:
        # 차이가 붙은 이름은 그곳의 시각이므로 UTC로 바꿔 돌려줍니다.
        if match.group(2) is not None:
            offset = _OFFSET_SIGNS[match.group(2)] + match.group(3)
            local = datetime.strptime(match.group(1) + offset, _LOCAL_STAMP_FORMAT)
            return local.astimezone(UTC)
        return datetime.strptime(match.group(1), _STAMP_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def parse_schedule(value: object) -> BackupSchedule:
    """
    설정에 저장된 값을 자동 백업의 주기로 풉니다. 모르는 값이면 기본값을 씁니다.

    @param value: 설정 저장소에서 읽은 값
    """
    try:
        return BackupSchedule(str(value))
    except ValueError:
        return SCHEDULE_DEFAULT


def latest_due_point(schedule: BackupSchedule, now_local: datetime, hour: int) -> datetime | None:
    """
    지금보다 앞선, 가장 가까운 백업 시각을 구합니다.

    @param schedule: 자동 백업의 주기
    @param now_local: 사용자의 시간대로 본 지금 시각
    @param hour: 백업하는 시(0~23)
    @returns: 그 시각. 자동 백업을 껐으면 None
    """
    if schedule is BackupSchedule.OFF:
        return None

    # 오늘의 백업 시각이 아직 오지 않았으면 어제의 것입니다.
    point = datetime.combine(now_local.date(), time(hour=hour), tzinfo=now_local.tzinfo)
    if point > now_local:
        point -= timedelta(days=1)
    if schedule is BackupSchedule.DAILY:
        return point

    # 매주는 가장 가까운 지난 일요일의 그 시각입니다.
    days_since_sunday = (point.weekday() - _SUNDAY) % 7
    return point - timedelta(days=days_since_sunday)


def is_backup_due(
    schedule: BackupSchedule,
    *,
    last_backup_at: datetime | None,
    now_local: datetime,
    hour: int,
) -> bool:
    """
    자동 백업을 할 때가 됐는지 봅니다. PC가 꺼져 있어 놓친 백업은 켜진 뒤에 합니다.

    @param schedule: 자동 백업의 주기
    @param last_backup_at: 가장 나중의 백업 시각. 없으면 None
    @param now_local: 사용자의 시간대로 본 지금 시각
    @param hour: 백업하는 시(0~23)
    """
    point = latest_due_point(schedule, now_local, hour)
    if point is None:
        return False
    if last_backup_at is None:
        return True
    return last_backup_at < point
