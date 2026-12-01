/**
 * @file page.tsx
 * @description 상태 표시 화면의 진입점 — 막과 가운데 마크만 그리는 투명한 화면을 엽니다.
 * @module app/overlay/page
 */

import type { ReactNode } from "react";

import { OverlayScreen } from "@/features/voice-status/components/overlay-screen/OverlayScreen";

/**
 * 상태 표시 화면을 그립니다.
 * @returns {ReactNode} 상태 표시 화면
 */
export default function OverlayPage(): ReactNode {
  return <OverlayScreen />;
}
