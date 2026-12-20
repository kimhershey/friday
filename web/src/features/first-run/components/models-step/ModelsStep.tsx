/**
 * @file ModelsStep.tsx
 * @description 첫 설정의 모델 단계 — 이 PC의 점검과 모델의 상태를 보이고, 모델 창을 여는 단추를 둡니다(UI-18).
 * @module features/first-run/components/models-step/ModelsStep
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  ModelRow,
  SetupRow,
  type ModelRowContent,
} from "@/features/first-run/components/setup-row/SetupRow";
import {
  chatModelTone,
  checkTone,
  formatGigabytesFromBytes,
  formatGigabytesFromMb,
  speechModelTone,
} from "@/features/first-run/lib/setupView";
import { switchTone } from "@/features/first-run/lib/startupView";
import {
  SETUP_STEPS,
  type ChatModel,
  type OsCheck,
  type PcChecks,
  type SetupStatus,
  type SpeechModel,
} from "@/features/first-run/types/setup";
import type { SwitchState } from "@/features/first-run/types/startup";
import { formatFileSize } from "@/features/models/lib/modelsView";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ModelsStep.module.css";

type ModelsStepProps = {
  /** 첫 설정의 상태 */
  status: SetupStatus;
  /** 전원 설정의 깨우기 타이머가 "사용"인지 */
  wakeTimers: SwitchState;
  /** 모델 창을 엽니다. */
  onOpenModels: () => void;
};

/**
 * 모델 단계를 그립니다.
 * @param {ModelsStepProps} props - 첫 설정의 상태, 깨우기 타이머의 상태, 모델 창을 여는 함수
 * @returns {ReactNode} 이 PC 점검, 모델, 모델 가져오기 단추
 */
export function ModelsStep({ status, wakeTimers, onOpenModels }: ModelsStepProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.firstRun;
  const { pc, models } = status;

  /** 운영체제 줄의 글을 고릅니다. */
  const osText = (os: OsCheck): string => {
    if (os.state === "ok") {
      return labels.pc.osOk;
    }
    if (os.state === "problem") {
      const found = [os.platform, os.version].filter((part) => part !== null).join(" ");
      return t("firstRun.pc.osProblem", { found });
    }
    // 호스트 에이전트가 붙지 않았는지, 붙었지만 판 번호를 모르는지를 가려 알립니다.
    if (os.platform === null) {
      return labels.pc.osUnknownAgent;
    }
    return labels.pc.osUnknownVersion;
  };

  /** GPU 메모리 줄의 글을 고릅니다. */
  const gpuText = (checks: PcChecks): string => {
    const budget = formatGigabytesFromMb(checks.gpuBudgetMb);
    if (checks.gpuTotalMb === null) {
      return t("firstRun.pc.gpuUnmeasured", { budget });
    }
    return t("firstRun.pc.gpuValue", { total: formatGigabytesFromMb(checks.gpuTotalMb), budget });
  };

  /** 디스크 줄의 글을 고릅니다. */
  const diskText = (checks: PcChecks): string => {
    if (checks.diskFreeBytes === null) {
      return labels.pc.diskUnknown;
    }
    return t("firstRun.pc.diskValue", { free: formatGigabytesFromBytes(checks.diskFreeBytes) });
  };

  /** 대화 모델의 줄에 적을 내용을 만듭니다. */
  const chatRow = (chat: ChatModel | null): ModelRowContent => {
    if (chat === null) {
      return {
        label: labels.models.chat,
        name: labels.models.chatEmpty,
        size: "",
        state: labels.models.chatStates.empty,
        tone: chatModelTone(null),
      };
    }
    let name = chat.name;
    if (chat.quantization !== null) {
      name = t("firstRun.models.chatName", { name: chat.name, quantization: chat.quantization });
    }
    return {
      label: labels.models.chat,
      name,
      size: formatFileSize(chat.sizeBytes),
      state: pickLabel(labels.models.chatStates, chat.status, chat.status),
      tone: chatModelTone(chat.status),
    };
  };

  /** 음성 모델의 줄에 적을 내용을 만듭니다. 크기는 음성 서버가 알려 주지 않아 적지 않습니다. */
  const speechRow = (label: string, model: SpeechModel): ModelRowContent => ({
    label,
    name: model.name,
    size: "",
    state: pickLabel(labels.models.speechStates, model.state, model.state),
    tone: speechModelTone(model.state),
  });

  /** 깨우기 타이머 줄의 글을 고릅니다. 꺼져 있으면 켜는 단계의 번호를 알려 줍니다. */
  const wakeTimersText = (state: SwitchState): string => {
    if (state === "on") {
      return labels.pc.wakeTimersOn;
    }
    if (state === "off") {
      return t("firstRun.pc.wakeTimersOff", { step: SETUP_STEPS.indexOf("startup") + 1 });
    }
    return labels.pc.wakeTimersUnknown;
  };

  const chromeText = pc.chrome === "ok" ? labels.pc.chromeOk : labels.pc.chromeProblem;
  const diskTone = pc.diskFreeBytes === null ? "warn" : "plain";

  return (
    <div>
      <p className={styles.heading}>{labels.pc.heading}</p>
      <SetupRow label={labels.pc.os} value={osText(pc.os)} tone={checkTone(pc.os.state)} />
      <SetupRow label={labels.pc.gpu} value={gpuText(pc)} tone="plain" />
      <SetupRow label={labels.pc.disk} value={diskText(pc)} tone={diskTone} />
      <SetupRow label={labels.pc.chrome} value={chromeText} tone={checkTone(pc.chrome)} />
      <SetupRow
        label={labels.pc.wakeTimers}
        value={wakeTimersText(wakeTimers)}
        tone={switchTone(wakeTimers)}
      />
      <SetupRow label={labels.pc.webcam} value={labels.pc.webcamValue} tone="muted" />

      <p className={`${styles.heading} ${styles.headingSpaced}`}>{labels.models.heading}</p>
      <ModelRow content={chatRow(models.chat)} />
      <ModelRow content={speechRow(labels.models.stt, models.stt)} />
      <ModelRow content={speechRow(labels.models.tts, models.tts)} />

      <div className={styles.actions}>
        <button type="button" className={styles.primaryButton} onClick={onOpenModels}>
          {labels.models.importButton}
        </button>
        <span className={styles.hint}>{labels.models.importHint}</span>
      </div>
      <p className={styles.note}>{labels.models.speechHint}</p>
      <p className={styles.note}>{labels.models.visionHint}</p>
    </div>
  );
}
