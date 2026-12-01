/**
 * @file page.tsx
 * @description 프라이데이 화면의 진입점 — 주 화면(HD-03)을 엽니다.
 * @module app/page
 */

import type { ReactNode } from "react";

import { HudScreen } from "@/features/hud/components/hud-screen/HudScreen";

/**
 * 주 화면을 그립니다.
 * @returns {ReactNode} 주 화면
 */
export default function HomePage(): ReactNode {
  return <HudScreen />;
}
