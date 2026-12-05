/**
 * @file OperatingTab.tsx
 * @description 설정 창의 운영 모드 탭 — 지금의 운영 모드를 보이고, PC를 켤 때 함께 시작할지를 바꾸고, Windows 자동 로그인의 상태를 보입니다(시안 WSettings).
 * @module features/settings/components/operating-tab/OperatingTab
 *
 * 양보하는 방식과 양보할 프로그램의 줄은 그 기능을 만드는 단계에서 더합니다.
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import type { StartupView } from "@/features/first-run/hooks/useStartup";
import { canSwitch } from "@/features/first-run/lib/startupView";
import { useSystemStatus } from "@/features/hud/hooks/useSystemStatus";
import { CheckRow, InfoRow } from "@/features/settings/components/setting-row/SettingRow";
import { useLocale } from "@/i18n/useLocale";

import styles from "./OperatingTab.module.css";

type OperatingTabProps = {
  /** 자동 시작의 상태와 바꾸는 동작 */
  startup: StartupView;
};

/**
 * 운영 모드 탭을 그립니다.
 * @param {OperatingTabProps} props - 자동 시작의 상태와 바꾸는 동작
 * @returns {ReactNode} 지금 모드, 자동 시작, 자동 로그인의 줄
 */
export function OperatingTab({ startup }: OperatingTabProps): ReactNode {
  const { strings } = useLocale();
  const system = useSystemStatus();
  const labels = strings.settings.operating;
  const { status } = startup;

  const operatingMode = system.status?.operatingMode ?? "unknown";
  const modeText =
    operatingMode === "unknown" ? labels.modeUnknown : strings.hud.system.mode[operatingMode];
  const autostart = status?.autostart ?? "unknown";
  const autoLogin = status?.autoLogin ?? "unknown";
  // Windows의 설정을 볼 수 없는 까닭. 볼 수 있거나 아직 읽지 못했으면 적지 않습니다.
  const unavailableNote =
    status === null || status.availability === "ready"
      ? null
      : strings.firstRun.startup.unavailable[status.availability];

  return (
    <div>
      <InfoRow label={labels.mode} value={modeText} />
      <CheckRow
        label={labels.autostart}
        isChecked={autostart === "on"}
        isDisabled={startup.isSaving || !canSwitch(status, autostart)}
        onChange={(isOn) => startup.save({ autostart: isOn })}
      />
      <InfoRow
        label={labels.autoLogin}
        value={strings.firstRun.startup.autoLoginStates[autoLogin]}
      />
      {unavailableNote !== null && (
        <p className={styles.hint} role="status">
          {unavailableNote}
        </p>
      )}
      {startup.noticeCode !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(
            strings.firstRun.notices,
            startup.noticeCode,
            strings.firstRun.notices.fallback,
          )}
        </p>
      )}
    </div>
  );
}
