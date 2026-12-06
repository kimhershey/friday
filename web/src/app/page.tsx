/**
 * @file page.tsx
 * @description 프라이데이 화면의 진입점 — 첫 설정을 마치지 않았으면 첫 설정 화면(UI-18)을, 마쳤으면 주 화면(HD-03)을 엽니다.
 * @module app/page
 */

import type { ReactNode } from "react";

import { SolidRegionReporter } from "@/common/components/solid-region-reporter/SolidRegionReporter";
import { SCREEN_VIEW_PARAM, WINDOW_VIEW, hasView } from "@/common/lib/screenView";
import { FirstRunGate } from "@/features/first-run/components/first-run-gate/FirstRunGate";
import { HudScreen } from "@/features/hud/components/hud-screen/HudScreen";

/**
 * 첫 설정 화면이나 주 화면을 그립니다. 호스트 에이전트의 창이 열었으면(view=window) 주 화면의 바탕을 비우고,
 * 판 밖의 클릭을 아래 창으로 넘길 수 있게 입력을 받는 자리를 창에 알립니다(UI-15).
 * @param {PageProps<"/">} props - 주소에 적힌 값
 * @returns {Promise<ReactNode>} 화면
 */
export default async function HomePage({ searchParams }: PageProps<"/">): Promise<ReactNode> {
  const search = await searchParams;
  const isWindowed = hasView(search[SCREEN_VIEW_PARAM], WINDOW_VIEW);

  return (
    <>
      {isWindowed && <SolidRegionReporter />}
      <FirstRunGate>
        <HudScreen isWindowed={isWindowed} />
      </FirstRunGate>
    </>
  );
}
