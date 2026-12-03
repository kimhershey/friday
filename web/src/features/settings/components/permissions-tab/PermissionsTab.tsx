/**
 * @file PermissionsTab.tsx
 * @description 설정 창의 권한 탭 — 승인을 묻는 방식(바꿀 수 없음), 대답을 기다리는 시간, 열어도 되는 내부 주소를 보입니다(시안 WSettings).
 * @module features/settings/components/permissions-tab/PermissionsTab
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { InternalHosts } from "@/features/settings/components/permissions-tab/InternalHosts";
import { InfoRow, SelectRow } from "@/features/settings/components/setting-row/SettingRow";
import { usePermissionSettings } from "@/features/settings/hooks/usePermissionSettings";
import { waitOptions } from "@/features/settings/lib/permissionSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./PermissionsTab.module.css";

type PermissionsTabProps = {
  /** 승인과 권한 창을 엽니다. */
  onOpenApprovals: () => void;
};

/**
 * 권한 탭을 그립니다.
 * @param {PermissionsTabProps} props - 승인과 권한 창을 여는 함수
 * @returns {ReactNode} 권한 설정의 줄들과 내부 주소 목록
 */
export function PermissionsTab({ onOpenApprovals }: PermissionsTabProps): ReactNode {
  const { strings, t } = useLocale();
  const view = usePermissionSettings();
  const labels = strings.settings.permissions;
  const { settings } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );

  if (settings === null) {
    return (
      <div>
        {view.noticeCode === null && <p className={styles.hint}>{labels.loading}</p>}
        {notice}
      </div>
    );
  }

  const options = waitOptions(settings).map((seconds) => ({
    value: String(seconds),
    label: t("settings.permissions.waitSeconds", { seconds }),
  }));

  return (
    <div>
      <InfoRow label={labels.ask} value={labels.alwaysOn} />
      <SelectRow
        label={labels.wait}
        value={String(settings.approvalWaitSeconds)}
        options={options}
        isDisabled={view.isSaving}
        onChange={(value) => view.changeApprovalWait(Number(value))}
      />
      <InfoRow label={labels.noAnswer} value={labels.noAnswerValue} />
      <InfoRow label={labels.forbidden} value={labels.fixed} />

      <InternalHosts
        settings={settings}
        isSaving={view.isSaving}
        onAdd={view.addHost}
        onRemove={view.removeHost}
      />
      {notice}

      <div className={styles.links}>
        <button type="button" className={styles.link} onClick={onOpenApprovals}>
          {labels.openApprovals}
        </button>
      </div>
    </div>
  );
}
