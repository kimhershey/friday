/**
 * @file HudScreen.tsx
 * @description 주 화면(HD-03)의 틀 — 판들이 놓이는 자리를 잡습니다.
 * @module features/hud/components/hud-screen/HudScreen
 *
 * 지금은 왼쪽 위의 시스템 판만 있습니다. 가운데 마크, 대화 창, 최근 수행, 알림, 작업 단계는
 * 해당 구현 단계에서 이 틀에 더합니다.
 */

import type { ReactNode } from "react";

import { SystemPanel } from "@/features/hud/components/system-panel/SystemPanel";

import styles from "./HudScreen.module.css";

/**
 * 주 화면의 틀을 그립니다.
 * @returns {ReactNode} 주 화면
 */
export function HudScreen(): ReactNode {
  return (
    <main className={styles.screen}>
      <div className={styles.leftColumn}>
        <SystemPanel />
      </div>
    </main>
  );
}
