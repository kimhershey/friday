/**
 * @file SettingsWindowBody.tsx
 * @description 설정 창(ST-01)의 내용 — 화면 탭, 권한 탭, 조용한 시간 탭, 시스템 탭, 백업 탭을 그립니다. 다른 탭은 그 기능을 만드는 단계에서 더합니다.
 * @module features/settings/components/settings-window/SettingsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { BackupTab } from "@/features/settings/components/backup-tab/BackupTab";
import { PermissionsTab } from "@/features/settings/components/permissions-tab/PermissionsTab";
import { QuietHoursTab } from "@/features/settings/components/quiet-hours-tab/QuietHoursTab";
import { ScreenTab } from "@/features/settings/components/screen-tab/ScreenTab";
import { SystemTab } from "@/features/settings/components/system-tab/SystemTab";
import { useUiSettings } from "@/features/settings/hooks/useUiSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SettingsWindowBody.module.css";

const TABS = ["screen", "permissions", "quietHours", "system", "backup"] as const;

type TabId = (typeof TABS)[number];

type SettingsWindowBodyProps = {
  /** 승인과 권한 창을 엽니다. */
  onOpenApprovals: () => void;
};

/**
 * 설정 창의 내용을 그립니다.
 * @param {SettingsWindowBodyProps} props - 승인과 권한 창을 여는 함수
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function SettingsWindowBody({ onOpenApprovals }: SettingsWindowBodyProps): ReactNode {
  const { strings } = useLocale();
  const view = useUiSettings();
  const [activeTab, setActiveTab] = useState<TabId>("screen");
  const idPrefix = useId();
  const labels = strings.settings;
  const panelId = `${idPrefix}-panel`;

  return (
    <div>
      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
        {TABS.map((tab) => (
          <button
            key={tab}
            type="button"
            role="tab"
            id={`${idPrefix}-${tab}`}
            aria-selected={activeTab === tab}
            aria-controls={panelId}
            className={activeTab === tab ? `${styles.tab} ${styles.tabActive}` : styles.tab}
            onClick={() => setActiveTab(tab)}
          >
            {labels.tabs[tab]}
          </button>
        ))}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`${idPrefix}-${activeTab}`}
        className={styles.panel}
      >
        {activeTab === "screen" && (
          <ScreenTab
            theme={view.theme}
            motion={view.motion}
            isSaving={view.isSaving}
            onChangeTheme={view.changeTheme}
            onChangeMotion={view.changeMotion}
          />
        )}
        {activeTab === "permissions" && <PermissionsTab onOpenApprovals={onOpenApprovals} />}
        {activeTab === "quietHours" && <QuietHoursTab />}
        {activeTab === "system" && (
          <SystemTab
            locale={view.locale}
            isSaving={view.isSaving}
            onChangeLocale={view.changeLocale}
          />
        )}
        {activeTab === "backup" && <BackupTab />}
        {view.noticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
          </p>
        )}
        <p className={styles.note}>{labels.note}</p>
      </div>
    </div>
  );
}
