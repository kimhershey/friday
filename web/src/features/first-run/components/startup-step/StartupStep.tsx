/**
 * @file StartupStep.tsx
 * @description 첫 설정의 자동 시작 단계 — PC를 켤 때 함께 시작할지, 깨우기 타이머를 켤지, 시작할 때의 모드를 고르고, Windows 자동 로그인이 켜져 있는지 보입니다(UI-18).
 * @module features/first-run/components/startup-step/StartupStep
 *
 * Windows의 자동 로그인은 프라이데이가 바꾸지 않습니다. 켜져 있는지만 보이고, 켜는 방법은 설치 문서에 둡니다.
 */

"use client";

import { useId, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import type { StartupView } from "@/features/first-run/hooks/useStartup";
import type { RowTone } from "@/features/first-run/lib/setupView";
import { canSwitch, switchTone } from "@/features/first-run/lib/startupView";
import type { SwitchState } from "@/features/first-run/types/startup";
import { SCREEN_MODES, type ScreenMode } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./StartupStep.module.css";

const TONE_CLASSES: Readonly<Record<RowTone, string>> = {
  ok: styles.toneOk,
  warn: styles.toneWarn,
  muted: styles.toneMuted,
  plain: "",
};

type SwitchRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 이름 아래에 작게 적는 설명 */
  hint: string;
  /** 설정의 지금 상태 */
  state: SwitchState;
  /** 바꿀 수 없는 동안 true */
  isDisabled: boolean;
  /** 켜거나 껐을 때 */
  onChange: (isOn: boolean) => void;
};

/**
 * 켜고 끄는 칸이 있는 줄을 그립니다.
 * @param {SwitchRowProps} props - 이름, 설명, 상태, 바꾸는 함수
 * @returns {ReactNode} 한 줄
 */
function SwitchRow({ label, hint, state, isDisabled, onChange }: SwitchRowProps): ReactNode {
  return (
    <label className={styles.row}>
      <span className={styles.label}>
        {label}
        <span className={styles.hint}>{hint}</span>
      </span>
      <input
        className={styles.toggle}
        type="checkbox"
        role="switch"
        checked={state === "on"}
        disabled={isDisabled}
        onChange={(event) => onChange(event.target.checked)}
      />
    </label>
  );
}

type StartupStepProps = {
  /** 자동 시작의 상태와 바꾸는 동작 */
  view: StartupView;
};

/**
 * 자동 시작 단계를 그립니다.
 * @param {StartupStepProps} props - 자동 시작의 상태와 바꾸는 동작
 * @returns {ReactNode} 자동 시작, 자동 로그인, 깨우기 타이머, 시작할 때의 모드
 */
export function StartupStep({ view }: StartupStepProps): ReactNode {
  const { strings } = useLocale();
  const modeId = useId();
  const labels = strings.firstRun.startup;
  const { status } = view;

  const autostart = status?.autostart ?? "unknown";
  const wakeTimers = status?.wakeTimers ?? "unknown";
  const autoLogin = status?.autoLogin ?? "unknown";
  // Windows의 설정을 볼 수 없는 까닭. 볼 수 있거나 아직 읽지 못했으면 적지 않습니다.
  const unavailableNote =
    status === null || status.availability === "ready"
      ? null
      : labels.unavailable[status.availability];

  /** 시작할 때의 모드를 바꿉니다. 고르는 칸에는 아는 모드만 있습니다. */
  const changeMode = (value: string): void => {
    const mode = SCREEN_MODES.find((candidate) => candidate === value);
    if (mode !== undefined) {
      view.save({ startMode: mode });
    }
  };

  return (
    <div>
      <SwitchRow
        label={labels.autostart}
        hint={labels.autostartHint}
        state={autostart}
        isDisabled={view.isSaving || !canSwitch(status, autostart)}
        onChange={(isOn) => view.save({ autostart: isOn })}
      />

      <div className={styles.row}>
        <span className={styles.label}>
          {labels.autoLogin}
          <span className={styles.hint}>{labels.autoLoginHint}</span>
        </span>
        <span className={`${styles.value} ${TONE_CLASSES[switchTone(autoLogin)]}`}>
          {labels.autoLoginStates[autoLogin]}
        </span>
      </div>

      <SwitchRow
        label={labels.wakeTimers}
        hint={labels.wakeTimersHint}
        state={wakeTimers}
        isDisabled={view.isSaving || !canSwitch(status, wakeTimers)}
        onChange={(isOn) => view.save({ wakeTimers: isOn })}
      />

      <div className={styles.row}>
        <label className={styles.label} htmlFor={modeId}>
          {labels.startMode}
        </label>
        <select
          id={modeId}
          className={styles.select}
          value={status?.startMode ?? ""}
          disabled={status === null || view.isSaving}
          onChange={(event) => changeMode(event.target.value)}
        >
          {SCREEN_MODES.map((mode: ScreenMode) => (
            <option key={mode} value={mode}>
              {labels.modes[mode]}
            </option>
          ))}
        </select>
      </div>

      {unavailableNote !== null && <p className={styles.note}>{unavailableNote}</p>}
      {view.noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.firstRun.notices, view.noticeCode, strings.firstRun.notices.fallback)}
        </p>
      )}
    </div>
  );
}
