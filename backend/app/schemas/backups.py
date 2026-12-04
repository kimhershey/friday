"""
@file backups.py
@description schema — 설정 창의 백업 탭이 보는 값(마지막 백업, 자동 백업의 주기, 백업 파일들)과 바꾸는 값의 모양입니다(NF-19).
@module backend.app.schemas.backups
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from shared.domain.backup import BackupSchedule


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class BackupFileView(_Schema):
    """
    백업 파일 하나.

    @param name: 파일 이름
    @param created_at: 만든 시각(UTC)
    @param size_bytes: 크기(바이트)
    """

    name: str
    created_at: datetime
    size_bytes: int


class BackupOverview(_Schema):
    """
    백업의 지금 상태.

    @param schedule: 자동 백업의 주기
    @param hour: 자동 백업을 하는 시(사용자의 시간대)
    @param keep: 남겨 두는 백업 파일의 수
    @param last_backup_at: 가장 나중에 만든 백업의 시각. 없으면 None
    @param is_running: 지금 백업을 만들고 있는지
    @param last_error: 가장 나중의 백업이 실패했으면 그 이유의 부호. 아니면 None
    @param folder: 백업 파일이 놓이는 이 PC의 폴더. 보여 주기만 하고 식별자로 쓰지 않습니다.
    @param files: 백업 파일들. 새것부터
    """

    schedule: BackupSchedule
    hour: int
    keep: int
    last_backup_at: datetime | None
    is_running: bool
    last_error: str | None
    folder: str | None
    files: list[BackupFileView]


class BackupSettingsBody(_Schema):
    """
    백업 탭에서 바꾸는 값.

    @param schedule: 자동 백업의 주기
    """

    schedule: BackupSchedule
