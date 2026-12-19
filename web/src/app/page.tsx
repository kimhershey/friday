/**
 * @file page.tsx
 * @description 프라이데이 화면의 진입점 — 첫 설정을 마치지 않았으면 첫 설정 화면(UI-18)을, 마쳤으면 주 화면(HD-03)을 엽니다.
 * @module app/page
 */

import type { ReactNode } from "react";

import { SolidRegionReporter } from "@/common/components/solid-region-reporter/SolidRegionReporter";
import {
  PANEL_ID_PARAM,
  PANEL_VIEW,
  SCREEN_VIEW_PARAM,
  SIDE_MARK_VIEW,
  SIDE_VIEW,
  WINDOW_VIEW,
  hasView,
  readPanelId,
} from "@/common/lib/screenView";
import { FirstRunGate } from "@/features/first-run/components/first-run-gate/FirstRunGate";
import { HostedSetupGate } from "@/features/first-run/components/first-run-gate/HostedSetupGate";
import { HudScreen } from "@/features/hud/components/hud-screen/HudScreen";
import { PanelScreen } from "@/features/hud/components/panel-screen/PanelScreen";
import { SideScreen } from "@/features/hud/components/side-screen/SideScreen";

/**
 * 첫 설정 화면이나 주 화면을 그립니다. 호스트 에이전트의 창이 열었으면(view=window) 주 화면의 바탕을 비우고,
 * 판 밖의 클릭을 아래 창으로 넘길 수 있게 입력을 받는 자리를 창에 알립니다(UI-15).
 * 보조 모니터의 창이 열었으면(view=side) 고른 판과 조작 중인 창의 표시만 그립니다(UI-11).
 * 판마다 창을 따로 띄울 때의 보조 모니터의 창(view=sidemark)에는 조작 중인 창의 표시만 그립니다. 그 창은 입력을 받지 않습니다.
 * 판마다 따로 띄운 작은 창이 열었으면(view=panel&id=판) 그 판 하나만 그립니다(UX-01~03).
 * @param {PageProps<"/">} props - 주소에 적힌 값
 * @returns {Promise<ReactNode>} 화면
 */
export default async function HomePage({ searchParams }: PageProps<"/">): Promise<ReactNode> {
  const search = await searchParams;
  const isWindowed = hasView(search[SCREEN_VIEW_PARAM], WINDOW_VIEW);

  // 판마다 따로 띄운 창에는 그 판 하나만 그립니다. 첫 설정을 마치기 전에는 첫 설정 화면의 창만 내용을 그립니다.
  const panelId = hasView(search[SCREEN_VIEW_PARAM], PANEL_VIEW)
    ? readPanelId(search[PANEL_ID_PARAM])
    : null;
  if (panelId === "setup") {
    return <HostedSetupGate isSetupWindow />;
  }
  if (panelId !== null) {
    return (
      <HostedSetupGate isSetupWindow={false}>
        <PanelScreen panelId={panelId} />
      </HostedSetupGate>
    );
  }

  // 판마다 창을 따로 띄울 때: 보조 모니터를 덮는 창에는 조작 중인 창의 표시만 그립니다. 판은 판의 창이 따로 그립니다.
  if (hasView(search[SCREEN_VIEW_PARAM], SIDE_MARK_VIEW)) {
    return <SideScreen hasPanels={false} />;
  }

  // 보조 모니터의 창에는 마크, 대화 판, 첫 설정 화면을 두지 않습니다.
  if (hasView(search[SCREEN_VIEW_PARAM], SIDE_VIEW)) {
    return (
      <>
        <SolidRegionReporter />
        <SideScreen />
      </>
    );
  }

  return (
    <>
      {isWindowed && <SolidRegionReporter />}
      <FirstRunGate>
        <HudScreen isWindowed={isWindowed} />
      </FirstRunGate>
    </>
  );
}
