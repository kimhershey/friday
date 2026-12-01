/**
 * @file StateLabel.tsx
 * @description 음성 상태의 이름표 — 최대화 모드에서 가운데 마크 아래에 상태의 이름을 글자로 보여 줍니다(UI-02).
 * @module features/voice-status/components/state-label/StateLabel
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import type { VoiceState } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./StateLabel.module.css";

type StateLabelProps = {
  /** 지금의 음성 상태 */
  state: VoiceState;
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
 * 상태의 이름표를 그립니다. 상태가 바뀌면 화면 읽기 프로그램에도 알립니다.
 * @param {StateLabelProps} props - 음성 상태
 * @returns {ReactNode} 이름표
 */
export function StateLabel({ state }: StateLabelProps): ReactNode {
  const { strings } = useLocale();

  return (
    <div className={`${styles.label} ${TONE_CLASSES[state]}`} role="status">
      <span className={styles.dot} aria-hidden="true" />
      <span>{pickLabel(strings.voiceStatus.state, state, state)}</span>
    </div>
  );
}
