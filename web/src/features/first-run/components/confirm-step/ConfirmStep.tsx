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
import { WAKE_TRIAL_TARGET } from "@/features/first-run/types/audio";
import type { SetupStatus } from "@/features/first-run/types/setup";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ConfirmStep.module.css";

type ConfirmStepProps = {
  /** 첫 설정의 상태 */
  status: SetupStatus;
  /** 호출어를 알아들은 횟수(0~3) */
  wakeCount: number;
  /** 마치는 요청을 보내는 중인지 */
  isCompleting: boolean;
  /** 시작 단추를 눌렀을 때 */
  onStart: () => void;
};

/**
 * 마지막 확인 단계를 그립니다.
 * @param {ConfirmStepProps} props - 첫 설정의 상태, 호출어를 알아들은 횟수, 보내는 중인지, 시작 단추의 동작
 * @returns {ReactNode} 요약과 시작 단추
 */
export function ConfirmStep(props: ConfirmStepProps): ReactNode {
  const { status, wakeCount, isCompleting, onStart } = props;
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

  return (
    <div>
      <SetupRow label={labels.audio} value={audioText} tone={audioTone} />
      <SetupRow label={labels.models} value={modelsText} tone={modelsTone} />
      {!hasChatModel(models) && <p className={styles.warning}>{labels.noChatModel}</p>}
      <p className={styles.note}>{labels.note}</p>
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
