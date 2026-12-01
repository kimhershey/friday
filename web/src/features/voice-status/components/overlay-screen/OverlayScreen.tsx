/**
 * @file OverlayScreen.tsx
 * @description 상태 표시 화면 — 호스트 에이전트가 다른 창 위에 띄우는, 막과 마크만 있는 투명한 화면입니다(UI-10).
 * @module features/voice-status/components/overlay-screen/OverlayScreen
 *
 * 메뉴와 판이 없고 입력을 받지 않습니다. 호출된 동안에만 막과 마크를 그립니다.
 */

"use client";

import type { ReactNode } from "react";

import { VoiceStage } from "@/features/voice-status/components/voice-stage/VoiceStage";
import { useVoiceStatus } from "@/features/voice-status/hooks/useVoiceStatus";

import styles from "./OverlayScreen.module.css";

/**
 * 상태 표시 화면을 그립니다.
 * @returns {ReactNode} 막과 마크
 */
export function OverlayScreen(): ReactNode {
  const presence = useVoiceStatus();

  return (
    <main className={styles.overlay}>
      <VoiceStage mode="minimized" status={presence.status} levels={presence.levels} />
    </main>
  );
}
