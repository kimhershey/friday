/**
 * @file HudScreen.tsx
 * @description 주 화면(HD-03)의 틀 — 막과 가운데 마크 위에 판들을 놓고, 메뉴와 기능 창을 띄웁니다.
 * @module features/hud/components/hud-screen/HudScreen
 *
 * 왼쪽에 시스템 판과 대화 판, 오른쪽 위에 메뉴와 최소화 단추가 있습니다. 최소화·음성 모드에서는 판을
 * 감추고 호출된 동안에만 막과 마크를 보입니다(UI-13). 판은 감추기만 하므로 하던 대화는 끊기지 않습니다.
 * 최근 수행, 알림, 작업 단계는 해당 구현 단계에서 이 틀에 더합니다.
 */

"use client";

import type { ReactNode } from "react";

import { ChatPanel } from "@/features/chat/components/chat-panel/ChatPanel";
import { HudWindows } from "@/features/hud/components/hud-windows/HudWindows";
import { SystemPanel } from "@/features/hud/components/system-panel/SystemPanel";
import { VoiceStage } from "@/features/voice-status/components/voice-stage/VoiceStage";
import { useVoiceStatus } from "@/features/voice-status/hooks/useVoiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HudScreen.module.css";

/**
 * 주 화면의 틀을 그립니다.
 * @returns {ReactNode} 주 화면
 */
export function HudScreen(): ReactNode {
  const { strings } = useLocale();
  const presence = useVoiceStatus();
  const isMinimized = presence.screenMode === "minimized";

  const minimize = (): void => presence.changeScreenMode("minimized");
  const maximize = (): void => presence.changeScreenMode("maximized");

  return (
    <main className={styles.screen}>
      <div className={styles.stageLayer}>
        <VoiceStage mode={presence.screenMode} status={presence.status} levels={presence.levels} />
      </div>

      <div hidden={isMinimized}>
        <span className={`${styles.corner} ${styles.cornerTopLeft}`} aria-hidden="true" />
        <span className={`${styles.corner} ${styles.cornerTopRight}`} aria-hidden="true" />
        <span className={`${styles.corner} ${styles.cornerBottomLeft}`} aria-hidden="true" />
        <span className={`${styles.corner} ${styles.cornerBottomRight}`} aria-hidden="true" />
        <div className={styles.leftColumn}>
          <div className={styles.systemSlot}>
            <SystemPanel />
          </div>
          <div className={styles.chatSlot}>
            <ChatPanel spokenTurn={presence.voiceTurn} onStopSpoken={presence.stopVoice} />
          </div>
        </div>
        <HudWindows onMinimize={minimize} />
      </div>

      {isMinimized && (
        <div className={styles.restore}>
          <button type="button" className={styles.restoreButton} onClick={maximize}>
            {strings.hud.maximizeButton}
          </button>
        </div>
      )}
    </main>
  );
}
