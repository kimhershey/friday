/**
 * @file backup.ts
 * @description 설정 창의 백업 탭이 다루는 값의 모양입니다. 백엔드(backend/app/schemas/backups.py)와 같습니다.
 * @module features/settings/types/backup
 */

/** 자동 백업의 주기. */
export const BACKUP_SCHEDULES = ["daily", "weekly", "off"] as const;

export type BackupSchedule = (typeof BACKUP_SCHEDULES)[number];

export type BackupFile = {
  /** 파일 이름 */
  name: string;
  /** 만든 시각(ISO 8601) */
  createdAt: string;
  /** 크기(바이트) */
  sizeBytes: number;
};

export type BackupOverview = {
  /** 자동 백업의 주기 */
  schedule: BackupSchedule;
  /** 자동 백업을 하는 시(0~23) */
  hour: number;
  /** 남겨 두는 백업 파일의 수 */
  keep: number;
  /** 가장 나중에 만든 백업의 시각. 없으면 null */
  lastBackupAt: string | null;
  /** 지금 백업을 만들고 있는지 */
  isRunning: boolean;
  /** 가장 나중의 백업이 실패한 이유의 코드. 실패하지 않았으면 null */
  lastError: string | null;
  /** 백업 파일이 놓이는 이 PC의 폴더. 알 수 없으면 null */
  folder: string | null;
  /** 백업 파일들. 새것부터 */
  files: BackupFile[];
};
