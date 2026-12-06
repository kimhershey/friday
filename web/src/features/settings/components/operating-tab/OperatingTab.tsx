/**
 * @file OperatingTab.tsx
 * @description 설정 창의 운영 모드 탭 — 지금의 운영 모드를 보이고, GPU를 양보하는 방식과 양보할 프로그램, PC를 켤 때 함께 시작할지를 바꾸고, Windows 자동 로그인의 상태를 보입니다(시안 WSettings).
 * @module features/settings/components/operating-tab/OperatingTab
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import type { StartupView } from "@/features/first-run/hooks/useStartup";
import { canSwitch } from "@/features/first-run/lib/startupView";
import { useSystemStatus } from "@/features/hud/hooks/useSystemStatus";
import { YieldPrograms } from "@/features/settings/components/operating-tab/YieldPrograms";
import {
  CheckRow,
  InfoRow,
  SelectRow,
} from "@/features/settings/components/setting-row/SettingRow";
import { useYieldSettings } from "@/features/settings/hooks/useYieldSettings";
import { YIELD_METHODS, type YieldMethod } from "@/features/settings/types/yieldSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./OperatingTab.module.css";

type OperatingTabProps = {
  /** 자동 시작의 상태와 바꾸는 동작 */
  startup: StartupView;
};

/**
 * 운영 모드 탭을 그립니다.
 * @param {OperatingTabProps} props - 자동 시작의 상태와 바꾸는 동작
 * @returns {ReactNode} 지금 모드, 양보하는 방식, 양보할 프로그램, 자동 시작, 자동 로그인의 줄
 */
export function OperatingTab({ startup }: OperatingTabProps): ReactNode {
  const { strings, t } = useLocale();
  const system = useSystemStatus();
  const yielding = useYieldSettings();
  const labels = strings.settings.operating;
  const { status } = startup;

  const operatingMode = system.status?.operatingMode ?? "unknown";
  const modeName =
    operatingMode === "unknown" ? labels.modeUnknown : strings.hud.system.mode[operatingMode];
  // 양보하는 중이면 어느 프로그램 때문인지 함께 적습니다.
  const yieldingTo = system.status?.yieldingTo ?? null;
  const modeText =
    yieldingTo === null
      ? modeName
      : t("settings.operating.modeYielding", { mode: modeName, program: yieldingTo });
  const methodOptions = YIELD_METHODS.map((method) => ({
    value: method,
    label: labels.methods[method],
  }));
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
      {yielding.settings !== null && (
        <>
          <SelectRow
            label={labels.method}
            value={yielding.settings.method}
            options={methodOptions}
            isDisabled={yielding.isSaving}
            onChange={(value) => yielding.changeMethod(value as YieldMethod)}
          />
          <p className={styles.methodHint}>{labels.methodHints[yielding.settings.method]}</p>
          <YieldPrograms
            settings={yielding.settings}
            candidates={yielding.candidates}
            isSaving={yielding.isSaving}
            onAdd={yielding.addProgram}
            onRemove={yielding.removeProgram}
          />
        </>
      )}
      {yielding.noticeCode !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(labels.notices, yielding.noticeCode, labels.notices.fallback)}
        </p>
      )}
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
      <p className={styles.hint}>{labels.keptWhileYielding}</p>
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
