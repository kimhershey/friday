/**
 * @file VoiceStage.tsx
 * @description 화면 전체의 검은 막과 가운데 마크를 화면 모드에 맞게 놓습니다(UI-10, UI-13).
 * @module features/voice-status/components/voice-stage/VoiceStage
 *
 * 최대화 모드에서는 옅은 막 위에 마크와 이름표를 늘 보입니다. 최소화·음성 모드에서는 호출된 동안에만
 * 막과 마크를 보이고, 대답이나 수행이 끝나면 걷습니다. 막과 마크는 클릭과 키 입력을 가로채지 않습니다.
 */

"use client";

import type { ReactNode, RefObject } from "react";

import { FridayMark } from "@/features/voice-status/components/friday-mark/FridayMark";
import { StateLabel } from "@/features/voice-status/components/state-label/StateLabel";
import {
  QUIET_STATES,
  type LevelReading,
  type ScreenMode,
  type VoiceStatus,
} from "@/features/voice-status/types/voiceStatus";

import styles from "./VoiceStage.module.css";

type VoiceStageProps = {
  /** 화면 모드 */
  mode: ScreenMode;
  /** 지금의 음성 상태. 아직 모르면 null */
  status: VoiceStatus | null;
  /** 마지막으로 받은 소리 크기 측정값 */
  levels: RefObject<LevelReading | null>;
};

/**
 * 막과 마크를 그립니다.
 * @param {VoiceStageProps} props - 화면 모드, 음성 상태, 측정값
 * @returns {ReactNode} 막과 마크. 상태를 아직 모르거나, 최소화·음성 모드에서 호출 전이면 아무것도 그리지 않습니다.
 */
export function VoiceStage({ mode, status, levels }: VoiceStageProps): ReactNode {
  // 첫 상태를 받기 전에 연결 끊김으로 잘못 보이지 않게 기다립니다.
  if (status === null) {
    return null;
  }
  const isMinimized = mode === "minimized";
  const isWaitingForCall = QUIET_STATES.includes(status.state);
  if (isMinimized && isWaitingForCall) {
    return null;
  }

  return (
    <div className={styles.stage}>
      <div className={isMinimized ? styles.filmMinimized : styles.film} aria-hidden="true" />
      <div className={isMinimized ? styles.markCentered : styles.markRaised}>
        <FridayMark status={status} levels={levels} />
        {!isMinimized && (
          <div className={styles.labelSlot}>
            <StateLabel state={status.state} work={status.work} />
          </div>
        )}
      </div>
    </div>
  );
}
