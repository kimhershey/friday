/**
 * @file StateLabel.tsx
 * @description 음성 상태의 이름표 — 최대화 모드에서 가운데 마크 아래에 상태의 이름을 글자로 보여 줍니다(UI-02).
 * @module features/voice-status/components/state-label/StateLabel
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useElapsedSeconds } from "@/features/voice-status/hooks/useElapsedSeconds";
import { isElapsedShown } from "@/features/voice-status/lib/workElapsed";
import type { VoiceState, WorkStatus } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./StateLabel.module.css";

type StateLabelProps = {
  /** 지금의 음성 상태 */
  state: VoiceState;
  /** 수행 중이면 지금 하는 일. 그 밖에는 null */
  work: WorkStatus | null;
};

const TONE_CLASSES: Readonly<Record<VoiceState, string>> = {
  idle: styles.toneAccent,
  listening: styles.toneAttention,
  thinking: styles.toneAttention,
  speaking: styles.toneSpeaking,
  working: styles.toneAccent,
  approval: styles.toneApproval,
  muted: styles.toneQuiet,
  unavailable: styles.toneQuiet,
};

/**
 * 수행하는 일의 이름을 적고, 오래 걸리면 지난 시간도 적습니다(AG-02).
 * @param {{ work: WorkStatus }} props - 지금 하는 일
 * @returns {ReactNode} 일의 이름과 지난 시간
 */
function WorkDetail({ work }: { work: WorkStatus }): ReactNode {
  const { t } = useLocale();
  const seconds = useElapsedSeconds(work.startedAt);
  // 금방 끝나는 일에 숫자가 깜빡이지 않도록, 정한 시간이 지난 뒤부터 지난 시간을 적습니다.
  const text = isElapsedShown(seconds)
    ? t("voiceStatus.workElapsed", { title: work.title, seconds })
    : work.title;

  return <div className={styles.detail}>{text}</div>;
}

/**
 * 상태의 이름표를 그립니다. 상태가 바뀌면 화면 읽기 프로그램에도 알립니다.
 * @param {StateLabelProps} props - 음성 상태와 수행하는 일
 * @returns {ReactNode} 이름표
 */
export function StateLabel({ state, work }: StateLabelProps): ReactNode {
  const { strings } = useLocale();

  return (
    <div className={styles.column}>
      <div className={`${styles.label} ${TONE_CLASSES[state]}`} role="status">
        <span className={styles.dot} aria-hidden="true" />
        <span>{pickLabel(strings.voiceStatus.state, state, state)}</span>
      </div>
      {work !== null && <WorkDetail work={work} />}
    </div>
  );
}
