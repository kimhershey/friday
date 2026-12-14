/**
 * @file SettingsWindowBody.tsx
 * @description 설정 창(ST-01)의 내용 — 음성, 화면, 단축키, 운영 모드, 권한, 조용한 시간, 시스템, 백업 탭을 그립니다.
 * @module features/settings/components/settings-window/SettingsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useStartup } from "@/features/first-run/hooks/useStartup";
import { BackupTab } from "@/features/settings/components/backup-tab/BackupTab";
import { HotkeysTab } from "@/features/settings/components/hotkeys-tab/HotkeysTab";
import { OperatingTab } from "@/features/settings/components/operating-tab/OperatingTab";
import { PermissionsTab } from "@/features/settings/components/permissions-tab/PermissionsTab";
import { QuietHoursTab } from "@/features/settings/components/quiet-hours-tab/QuietHoursTab";
import { ScreenTab } from "@/features/settings/components/screen-tab/ScreenTab";
import { SystemTab } from "@/features/settings/components/system-tab/SystemTab";
import { VoiceTab } from "@/features/settings/components/voice-tab/VoiceTab";
import { useUiSettings } from "@/features/settings/hooks/useUiSettings";
import type { WindowPlacesControl } from "@/features/hud/types/windowPositions";
import type { SecondaryViewControl } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SettingsWindowBody.module.css";

const TABS = [
  "voice",
  "screen",
  "hotkeys",
  "operating",
  "permissions",
  "quietHours",
  "system",
  "backup",
] as const;

type TabId = (typeof TABS)[number];

type SettingsWindowBodyProps = {
  /** 승인과 권한 창을 엽니다. */
  onOpenApprovals: () => void;
  /** 보조 모니터에 띄울 것과 그것을 바꾸는 동작. 화면 탭에 넘깁니다. */
  secondary: SecondaryViewControl;
  /** 옮긴 창을 처음 자리로 되돌리는 동작. 화면 탭에 넘깁니다. */
  windowPlaces: WindowPlacesControl;
};

/**
 * 설정 창의 내용을 그립니다.
 * @param {SettingsWindowBodyProps} props - 승인과 권한 창을 여는 함수, 보조 모니터에 띄울 것, 창의 자리를 되돌리는 동작
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function SettingsWindowBody({
  onOpenApprovals,
  secondary,
  windowPlaces,
}: SettingsWindowBodyProps): ReactNode {
  const { strings } = useLocale();
  const view = useUiSettings();
  // 시작할 때의 모드(화면 탭)와 자동 시작(운영 모드 탭)이 같은 상태를 쓰므로 창이 한 번만 읽습니다.
  const startup = useStartup();
  const [activeTab, setActiveTab] = useState<TabId>("voice");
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
            startup={startup}
            veil={view.veil}
            panelOpacity={view.panelOpacity}
            secondary={secondary}
            windowPlaces={windowPlaces}
          />
        )}
        {activeTab === "voice" && <VoiceTab />}
        {activeTab === "hotkeys" && <HotkeysTab />}
        {activeTab === "operating" && <OperatingTab startup={startup} />}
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
        {activeTab === "screen" && startup.noticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(
              strings.firstRun.notices,
              startup.noticeCode,
              strings.firstRun.notices.fallback,
            )}
          </p>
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
