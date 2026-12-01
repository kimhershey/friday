/**
 * @file SettingsWindowBody.tsx
 * @description 설정 창(ST-01)의 내용 — 화면 탭과 시스템 탭을 그립니다. 다른 탭은 그 기능을 만드는 단계에서 더합니다.
 * @module features/settings/components/settings-window/SettingsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { ScreenTab } from "@/features/settings/components/screen-tab/ScreenTab";
import { SystemTab } from "@/features/settings/components/system-tab/SystemTab";
import { useUiSettings } from "@/features/settings/hooks/useUiSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SettingsWindowBody.module.css";

const TABS = ["screen", "system"] as const;

type TabId = (typeof TABS)[number];

/**
 * 설정 창의 내용을 그립니다.
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function SettingsWindowBody(): ReactNode {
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
          <ScreenTab theme={view.theme} isSaving={view.isSaving} onChangeTheme={view.changeTheme} />
        )}
        {activeTab === "system" && (
          <SystemTab
            locale={view.locale}
            isSaving={view.isSaving}
            onChangeLocale={view.changeLocale}
          />
        )}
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
