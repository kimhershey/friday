/**
 * @file backup.ts
 * @description 백업의 상태를 읽고, 시각과 크기를 화면에 적을 글로 바꿉니다.
 * @module features/settings/lib/backup
 */

import {
  BACKUP_SCHEDULES,
  type BackupFile,
  type BackupOverview,
  type BackupSchedule,
} from "@/features/settings/types/backup";

const BYTES_PER_UNIT = 1024;
const SIZE_UNITS = ["B", "KB", "MB", "GB"] as const;
const HOURS_PER_DAY = 24;

/**
 * 값이 자동 백업의 주기의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
export function isBackupSchedule(value: unknown): value is BackupSchedule {
  return BACKUP_SCHEDULES.some((schedule) => schedule === value);
}

/**
 * 값이 글이거나 null인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 글이거나 null이면 true
 */
function isTextOrNull(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

/**
 * 백엔드가 준 백업 파일 하나를 읽습니다.
 * @param {unknown} data - 파일의 JSON
 * @returns {BackupFile | null} 읽은 파일. 모양이 다르면 null
 */
function parseBackupFile(data: unknown): BackupFile | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { name, created_at: createdAt, size_bytes: sizeBytes } = record;
  if (typeof name !== "string" || typeof createdAt !== "string" || typeof sizeBytes !== "number") {
    return null;
  }
  return { name, createdAt, sizeBytes };
}

/**
 * 백엔드가 준 백업의 상태를 읽습니다.
 * @param {unknown} data - 상태의 JSON
 * @returns {BackupOverview | null} 읽은 상태. 모양이 다르면 null
 */
export function parseBackupOverview(data: unknown): BackupOverview | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { schedule, hour, keep, folder } = record;
  const lastBackupAt = record.last_backup_at;
  const lastError = record.last_error;

  // 1) 낱값의 모양을 확인합니다.
  if (!isBackupSchedule(schedule) || typeof hour !== "number" || typeof keep !== "number") {
    return null;
  }
  if (typeof record.is_running !== "boolean" || !Array.isArray(record.files)) {
    return null;
  }
  if (!isTextOrNull(lastBackupAt) || !isTextOrNull(lastError) || !isTextOrNull(folder)) {
    return null;
  }

  // 2) 파일을 하나씩 읽습니다. 하나라도 모양이 다르면 받지 않습니다.
  const files: BackupFile[] = [];
  for (const item of record.files) {
    const file = parseBackupFile(item);
    if (file === null) {
      return null;
    }
    files.push(file);
  }

  return {
    schedule,
    hour,
    keep,
    lastBackupAt,
    isRunning: record.is_running,
    lastError,
    folder,
    files,
  };
}

/**
 * 주기를 바꾸는 요청에서 주기만 고릅니다. 모르는 항목이나 모르는 주기가 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {{ schedule: BackupSchedule } | null} 백엔드로 넘길 내용. 올바르지 않으면 null
 */
export function sanitizeBackupSettings(
  body: Record<string, unknown>,
): { schedule: BackupSchedule } | null {
  const names = Object.keys(body);
  const { schedule } = body;
  if (names.length !== 1 || !isBackupSchedule(schedule)) {
    return null;
  }
  return { schedule };
}

/**
 * 시를 "03:00" 꼴로 적습니다.
 * @param {number} hour - 시(0~23)
 * @returns {string} 두 자리 시와 "00"분
 */
export function formatBackupHour(hour: number): string {
  const safeHour = Math.min(Math.max(Math.trunc(hour), 0), HOURS_PER_DAY - 1);
  return `${String(safeHour).padStart(2, "0")}:00`;
}

/**
 * 시각을 "11-29 03:00" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @returns {string} 달, 날, 시, 분. 읽을 수 없는 시각이면 빈 글
 */
export function formatBackupTime(isoTime: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${month}-${day} ${hours}:${minutes}`;
}

/**
 * 바이트 수를 읽기 쉬운 크기로 적습니다.
 * @param {number} bytes - 크기(바이트)
 * @returns {string} "512B", "1.5KB", "3.2MB" 꼴
 */
export function formatBackupSize(bytes: number): string {
  let value = Math.max(bytes, 0);
  let unitIndex = 0;
  // 다음 단위로 넘길 수 있는 동안 1024로 나눕니다.
  while (value >= BYTES_PER_UNIT && unitIndex < SIZE_UNITS.length - 1) {
    value /= BYTES_PER_UNIT;
    unitIndex += 1;
  }
  const unit = SIZE_UNITS[unitIndex];
  if (unitIndex === 0) {
    return `${value}${unit}`;
  }
  return `${value.toFixed(1)}${unit}`;
}
