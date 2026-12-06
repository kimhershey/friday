/**
 * @file page.tsx
 * @description 상태 표시 화면의 진입점 — 막과 가운데 마크만 그리는 투명한 화면을 엽니다.
 * @module app/overlay/page
 */

import type { ReactNode } from "react";

import { SCREEN_VIEW_PARAM, VEIL_VIEW, hasView } from "@/common/lib/screenView";
import { OverlayScreen } from "@/features/voice-status/components/overlay-screen/OverlayScreen";

/**
 * 상태 표시 화면을 그립니다. 주 모니터가 아닌 모니터의 창이 열었으면(view=veil) 마크 없이 막만 그립니다.
 * @param {PageProps<"/overlay">} props - 주소에 적힌 값
 * @returns {Promise<ReactNode>} 상태 표시 화면
 */
export default async function OverlayPage({
  searchParams,
}: PageProps<"/overlay">): Promise<ReactNode> {
  const search = await searchParams;
  const isVeilOnly = hasView(search[SCREEN_VIEW_PARAM], VEIL_VIEW);

  return <OverlayScreen isVeilOnly={isVeilOnly} />;
}
