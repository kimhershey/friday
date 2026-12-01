/**
 * @file HudScreen.tsx
 * @description 주 화면(HD-03)의 틀 — 판들이 놓이는 자리를 잡고, 그 위에 메뉴와 기능 창을 띄웁니다.
 * @module features/hud/components/hud-screen/HudScreen
 *
 * 왼쪽에 시스템 판과 대화 판, 오른쪽 위에 메뉴 단추가 있습니다. 가운데 마크, 최근 수행, 알림,
 * 작업 단계는 해당 구현 단계에서 이 틀에 더합니다.
 */

import type { ReactNode } from "react";

import { ChatPanel } from "@/features/chat/components/chat-panel/ChatPanel";
import { HudWindows } from "@/features/hud/components/hud-windows/HudWindows";
import { SystemPanel } from "@/features/hud/components/system-panel/SystemPanel";

import styles from "./HudScreen.module.css";

/**
 * 주 화면의 틀을 그립니다.
 * @returns {ReactNode} 주 화면
 */
export function HudScreen(): ReactNode {
  return (
    <main className={styles.screen}>
      <span className={`${styles.corner} ${styles.cornerTopLeft}`} aria-hidden="true" />
      <span className={`${styles.corner} ${styles.cornerTopRight}`} aria-hidden="true" />
      <span className={`${styles.corner} ${styles.cornerBottomLeft}`} aria-hidden="true" />
      <span className={`${styles.corner} ${styles.cornerBottomRight}`} aria-hidden="true" />
      <div className={styles.leftColumn}>
        <div className={styles.systemSlot}>
          <SystemPanel />
        </div>
        <div className={styles.chatSlot}>
          <ChatPanel />
        </div>
      </div>
      <HudWindows />
    </main>
  );
}
