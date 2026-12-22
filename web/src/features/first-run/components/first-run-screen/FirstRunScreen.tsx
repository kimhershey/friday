/**
 * @file FirstRunScreen.tsx
 * @description 첫 설정 화면(UI-18)의 틀 — 막 위에 마크와 안내, 단계의 창을 놓고, 시작 단추로 첫 설정을 마칩니다.
 * @module features/first-run/components/first-run-screen/FirstRunScreen
 *
 * 단계는 탭으로 오가며 순서를 강제하지 않습니다. 모델 가져오기 단추는 주 화면과 같은 모델 창을 이 화면 위에 띄웁니다.
 * 왼쪽 마크는 실제 음성 상태를 따릅니다. 호출어를 불러 보면 듣는 모습으로 바뀌고, 그 바뀜을 세어 알아들은 횟수로 보입니다.
 * 시작을 누르면 첫 설정을 마쳤다고 적고, 화면을 최소화·음성 모드로 바꾼 뒤 주 화면으로 넘어갑니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import {
  FloatingWindow,
  type FloatingWindowLabels,
} from "@/common/components/floating-window/FloatingWindow";
import { pickLabel } from "@/common/lib/pickLabel";
import { AudioStep } from "@/features/first-run/components/audio-step/AudioStep";
import { ConfirmStep } from "@/features/first-run/components/confirm-step/ConfirmStep";
import { ModelsStep } from "@/features/first-run/components/models-step/ModelsStep";
import { StartupStep } from "@/features/first-run/components/startup-step/StartupStep";
import { useSetup } from "@/features/first-run/hooks/useSetup";
import { useStartup } from "@/features/first-run/hooks/useStartup";
import { useWakeTrial } from "@/features/first-run/hooks/useWakeTrial";
import { SETUP_STEPS, type SetupStatus, type SetupStep } from "@/features/first-run/types/setup";
import { ModelsWindowBody } from "@/features/models/components/models-window/ModelsWindowBody";
import { CallNameRow } from "@/features/settings/components/call-name-row/CallNameRow";
import { useUserProfile } from "@/features/settings/hooks/useUserProfile";
import { FridayMark } from "@/features/voice-status/components/friday-mark/FridayMark";
import { useVoiceStatus } from "@/features/voice-status/hooks/useVoiceStatus";
import { requestScreenMode } from "@/features/voice-status/services/voiceStatusClient";
import type { VoiceStatus } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./FirstRunScreen.module.css";

/** 음성 상태의 첫 값을 받기 전에는 마크를 기다리는 모습으로 둡니다. */
const WAITING_STATUS: VoiceStatus = {
  state: "idle",
  followUpSeconds: null,
  work: null,
  wakePreparing: false,
};

type FirstRunScreenProps = {
  /** 웹 서버가 화면을 처음 그릴 때 읽어 둔 첫 설정의 상태 */
  initialStatus: SetupStatus;
  /** 첫 설정을 마쳤을 때. 주 화면으로 넘어갑니다. */
  onDone: () => void;
};

/**
 * 첫 설정 화면을 그립니다.
 * @param {FirstRunScreenProps} props - 처음의 상태와, 마쳤을 때의 동작
 * @returns {ReactNode} 첫 설정 화면
 */
export function FirstRunScreen({ initialStatus, onDone }: FirstRunScreenProps): ReactNode {
  const { strings, t } = useLocale();
  const view = useSetup(initialStatus);
  const voice = useVoiceStatus();
  const voiceStatus = voice.status ?? WAITING_STATUS;
  const wakeCount = useWakeTrial(voice.status?.state ?? null);
  // 깨우기 타이머는 모델 단계의 점검 줄에도, 마지막 확인에도 보이므로 화면이 한 번만 읽어 나눠 줍니다.
  const startup = useStartup();
  // 프라이데이가 사용자를 부르는 이름. 첫 화면에서 정하고, 뒤에 설정 창의 시스템 탭에서 바꿉니다.
  const profile = useUserProfile();
  const [activeStep, setActiveStep] = useState<SetupStep>(SETUP_STEPS[0]);
  const [isModelsWindowOpen, setIsModelsWindowOpen] = useState(false);
  const idPrefix = useId();
  const labels = strings.firstRun;
  const windowLabels: FloatingWindowLabels = strings.hud.window;
  const titleId = `${idPrefix}-title`;
  const panelId = `${idPrefix}-panel`;
  const modelsTitleId = `${idPrefix}-models-title`;

  /** 시작 단추: 마쳤다고 적고, 트레이에서 기다리는 모드로 바꾼 뒤 주 화면으로 넘어갑니다. */
  const start = (): void => {
    const run = async (): Promise<void> => {
      const isCompleted = await view.complete();
      if (!isCompleted) {
        return;
      }
      // 모드를 바꾸지 못해도 주 화면은 엽니다. 주 화면이 백엔드의 모드를 따릅니다.
      await requestScreenMode("minimized");
      onDone();
    };
    void run();
  };

  return (
    <main className={styles.screen} data-solid>
      <div className={styles.film} aria-hidden="true" />

      <div className={styles.intro}>
        <div className={styles.mark}>
          <FridayMark status={voiceStatus} levels={voice.levels} />
        </div>
        <div className={styles.caption}>
          <p className={styles.captionTitle}>{labels.caption.title}</p>
          <p className={styles.captionText}>{labels.caption.description}</p>
        </div>
      </div>

      <section className={styles.window} aria-labelledby={titleId}>
        <h1 id={titleId} className={styles.title}>
          {labels.title}
        </h1>
        <div className={styles.callName}>
          <CallNameRow view={profile} />
        </div>
        <div className={styles.tabs} role="tablist" aria-label={labels.stepsLabel}>
          {SETUP_STEPS.map((step, index) => (
            <button
              key={step}
              type="button"
              role="tab"
              id={`${idPrefix}-${step}`}
              aria-selected={activeStep === step}
              aria-controls={panelId}
              className={activeStep === step ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => setActiveStep(step)}
            >
              {t("firstRun.stepTab", { number: index + 1, name: labels.steps[step] })}
            </button>
          ))}
        </div>

        <div id={panelId} role="tabpanel" aria-labelledby={`${idPrefix}-${activeStep}`}>
          {activeStep === "audio" && (
            <AudioStep wakeCount={wakeCount} isWakePreparing={voiceStatus.wakePreparing} />
          )}
          {activeStep === "models" && (
            <ModelsStep
              status={view.status}
              wakeTimers={startup.status?.wakeTimers ?? "unknown"}
              onOpenModels={() => setIsModelsWindowOpen(true)}
            />
          )}
          {activeStep === "startup" && <StartupStep view={startup} />}
          {activeStep === "confirm" && (
            <ConfirmStep
              status={view.status}
              wakeCount={wakeCount}
              startup={startup.status}
              isCompleting={view.isCompleting}
              onStart={start}
            />
          )}
          {view.noticeCode !== null && (
            <p className={styles.notice} role="alert">
              {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
            </p>
          )}
        </div>
      </section>

      {isModelsWindowOpen && (
        <FloatingWindow
          titleId={modelsTitleId}
          title={strings.hud.menu.items.models.name}
          labels={windowLabels}
          onClose={() => setIsModelsWindowOpen(false)}
        >
          <ModelsWindowBody />
        </FloatingWindow>
      )}
    </main>
  );
}
