/**
 * @file BackupTab.tsx
 * @description 설정 창의 백업 탭 — 마지막 백업, 자동 백업의 주기, 백업에 넣는 것을 보이고 지금 백업을 요청합니다(시안 WSettings, NF-19).
 * @module features/settings/components/backup-tab/BackupTab
 *
 * 되살리는 일은 프라이데이를 멈춘 뒤 복원 명령으로 합니다. 그래서 복원 단추는 두지 않고 방법을 적어 둡니다.
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { InfoRow, SelectRow } from "@/features/settings/components/setting-row/SettingRow";
import { useBackups } from "@/features/settings/hooks/useBackups";
import {
  formatBackupHour,
  formatBackupSize,
  formatBackupTime,
  isBackupSchedule,
} from "@/features/settings/lib/backup";
import { BACKUP_SCHEDULES, type BackupOverview } from "@/features/settings/types/backup";
import { useLocale } from "@/i18n/useLocale";

import styles from "./BackupTab.module.css";

/**
 * 백업 탭을 그립니다.
 * @returns {ReactNode} 백업의 상태와 동작
 */
export function BackupTab(): ReactNode {
  const { strings, t } = useLocale();
  const view = useBackups();
  const labels = strings.settings.backup;
  const { overview } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );

  if (overview === null) {
    return (
      <div>
        {view.noticeCode === null && <p className={styles.hint}>{labels.loading}</p>}
        {notice}
      </div>
    );
  }

  /** 마지막 백업의 줄에 적을 글을 고릅니다. */
  const lastBackupText = (current: BackupOverview): string => {
    if (current.isRunning) {
      return labels.running;
    }
    if (current.lastBackupAt === null) {
      return labels.none;
    }
    return formatBackupTime(current.lastBackupAt);
  };

  const hour = formatBackupHour(overview.hour);
  const scheduleOptions = BACKUP_SCHEDULES.map((schedule) => ({
    value: schedule,
    label: t(`settings.backup.schedules.${schedule}`, { hour }),
  }));
  const changeSchedule = (value: string): void => {
    if (isBackupSchedule(value)) {
      view.changeSchedule(value);
    }
  };
  const isBusy = view.isSaving || overview.isRunning;

  return (
    <div>
      <InfoRow label={labels.last} value={lastBackupText(overview)} />
      <SelectRow
        label={labels.schedule}
        value={overview.schedule}
        options={scheduleOptions}
        isDisabled={view.isSaving}
        onChange={changeSchedule}
      />
      <InfoRow label={labels.contents} hint={labels.contentsHint} value={labels.contentsValue} />
      {overview.folder !== null && <InfoRow label={labels.folder} value={overview.folder} />}

      <div className={styles.actions}>
        <button
          type="button"
          className={styles.primaryButton}
          disabled={isBusy}
          onClick={view.backupNow}
        >
          {overview.isRunning ? labels.running : labels.backupNow}
        </button>
      </div>

      {overview.lastError !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(labels.errors, overview.lastError, labels.errors.fallback)}
        </p>
      )}
      {notice}

      {overview.files.length > 0 && (
        <section aria-label={labels.files}>
          <p className={styles.heading}>
            {t("settings.backup.filesKept", { keep: overview.keep })}
          </p>
          <ul className={styles.files}>
            {overview.files.map((file) => (
              <li key={file.name} className={styles.file}>
                <span className={styles.fileName}>{file.name}</span>
                <span className={styles.fileMeta}>{formatBackupTime(file.createdAt)}</span>
                <span className={styles.fileMeta}>{formatBackupSize(file.sizeBytes)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className={styles.hint}>{labels.restoreHint}</p>
      <p className={styles.command}>{labels.restoreCommandInstalled}</p>
      <p className={styles.command}>{labels.restoreCommand}</p>
      <p className={styles.hint}>{labels.note}</p>
    </div>
  );
}
