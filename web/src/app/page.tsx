/**
 * @file page.tsx
 * @description 프라이데이 화면의 진입점 — 첫 설정을 마치지 않았으면 첫 설정 화면(UI-18)을, 마쳤으면 주 화면(HD-03)을 엽니다.
 * @module app/page
 */

import type { ReactNode } from "react";

import { FirstRunGate } from "@/features/first-run/components/first-run-gate/FirstRunGate";
import { HudScreen } from "@/features/hud/components/hud-screen/HudScreen";

/**
 * 첫 설정 화면이나 주 화면을 그립니다.
 * @returns {ReactNode} 화면
 */
export default function HomePage(): ReactNode {
  return (
    <FirstRunGate>
      <HudScreen />
    </FirstRunGate>
  );
}
