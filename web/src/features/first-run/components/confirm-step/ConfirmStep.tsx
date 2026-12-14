/**
 * @file ConfirmStep.tsx
 * @description 첫 설정의 마지막 확인 단계 — 준비된 것을 요약해 보이고, 시작 단추로 첫 설정을 마칩니다(UI-18).
 * @module features/first-run/components/confirm-step/ConfirmStep
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { SetupRow } from "@/features/first-run/components/setup-row/SetupRow";
import {
  SETUP_MODEL_COUNT,
  countReadyModels,
  formatGigabytesFromMb,
  hasChatModel,
} from "@/features/first-run/lib/setupView";
import { isAutostartOff, switchTone } from "@/features/first-run/lib/startupView";
import { WAKE_TRIAL_TARGET } from "@/features/first-run/types/audio";
import type { SetupStatus } from "@/features/first-run/types/setup";
import type { StartupStatus } from "@/features/first-run/types/startup";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ConfirmStep.module.css";

type ConfirmStepProps = {
  /** 첫 설정의 상태 */
  status: SetupStatus;
  /** 호출어를 알아들은 횟수(0~3) */
  wakeCount: number;
  /** 자동 시작의 상태. 아직 읽지 못했으면 null */
  startup: StartupStatus | null;
  /** 마치는 요청을 보내는 중인지 */
  isCompleting: boolean;
  /** 시작 단추를 눌렀을 때 */
  onStart: () => void;
};

/**
 * 마지막 확인 단계를 그립니다.
 * @param {ConfirmStepProps} props - 첫 설정의 상태, 호출어를 알아들은 횟수, 자동 시작의 상태, 보내는 중인지, 시작 단추의 동작
 * @returns {ReactNode} 요약과 시작 단추
 */
export function ConfirmStep(props: ConfirmStepProps): ReactNode {
  const { status, wakeCount, startup, isCompleting, onStart } = props;
  const { strings, t } = useLocale();
  const labels = strings.firstRun.confirm;
  const { models } = status;

  const readyCount = countReadyModels(models);
  const modelsText = t("firstRun.confirm.modelsValue", {
    ready: readyCount,
    used: formatGigabytesFromMb(models.usedMb),
    budget: formatGigabytesFromMb(models.budgetMb),
  });
  const modelsTone = readyCount === SETUP_MODEL_COUNT ? "ok" : "warn";
  const audioText = pickLabel(labels.audioStates, String(wakeCount), "");
  const audioTone = wakeCount === WAKE_TRIAL_TARGET ? "ok" : "warn";

  /** 자동 시작 줄의 글을 만듭니다: 켜져 있는지와 시작할 때의 모드. */
  const startupText = (): string => {
    if (startup === null) {
      return labels.startupChecking;
    }
    const mode = strings.firstRun.startup.modes[startup.startMode];
    return t(`firstRun.confirm.startupStates.${startup.autostart}`, { mode });
  };
  const startupTone = startup === null ? "muted" : switchTone(startup.autostart);
  // 자동 시작을 껐으면 "PC를 켜면 바로 시작합니다"라는 말을 뺀 안내를 보입니다.
  const noteText = isAutostartOff(startup) ? labels.noteWithoutAutostart : labels.note;

  return (
    <div>
      <SetupRow label={labels.audio} value={audioText} tone={audioTone} />
      <SetupRow label={labels.models} value={modelsText} tone={modelsTone} />
      <SetupRow label={labels.startup} value={startupText()} tone={startupTone} />
      {!hasChatModel(models) && <p className={styles.warning}>{labels.noChatModel}</p>}
      <p className={styles.note}>{noteText}</p>
      <div className={styles.actions}>
        <button
          type="button"
          className={styles.primaryButton}
          disabled={isCompleting}
          onClick={onStart}
        >
          {isCompleting ? labels.starting : labels.start}
        </button>
      </div>
    </div>
  );
}
