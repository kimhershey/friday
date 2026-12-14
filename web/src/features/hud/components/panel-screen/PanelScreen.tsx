/**
 * @file PanelScreen.tsx
 * @description 판이나 기능 창 하나만 작은 창 안에 그리는 화면 — 주소에 적힌 판을 골라 그립니다(UX-01~03).
 * @module features/hud/components/panel-screen/PanelScreen
 *
 * 호스트 에이전트가 판마다 작은 창을 띄우고 이 화면을 엽니다(`/?view=panel&id=판`). 한 화면에 모아 그리는
 * 주 화면(HudScreen)과 같은 판을 쓰되, 주 화면이 쥐던 것(어느 창이 열렸는지, 대화 판을 넓혔는지)은 창끼리 알립니다.
 */

"use client";

import type { ReactNode } from "react";

import type { PanelId } from "@/common/lib/screenView";
import { HostedChatPanel } from "@/features/hud/components/hosted-panels/HostedChatPanel";
import { HostedDock } from "@/features/hud/components/hosted-panels/HostedDock";
import { HostedFloat } from "@/features/hud/components/hosted-panels/HostedFloat";
import { HostedNotices } from "@/features/hud/components/hosted-panels/HostedNotices";
import { HostedSideMonitorPanel } from "@/features/hud/components/hosted-panels/HostedSideMonitorPanel";
import { HostedSidePanel } from "@/features/hud/components/hosted-panels/HostedSidePanel";

type PanelScreenProps = {
  /** 그릴 판. 첫 설정 화면은 여기서 그리지 않습니다. */
  panelId: Exclude<PanelId, "setup">;
};

/**
 * 판 하나를 그립니다.
 * @param {PanelScreenProps} props - 그릴 판
 * @returns {ReactNode} 작은 창 가득 그린 판
 */
export function PanelScreen({ panelId }: PanelScreenProps): ReactNode {
  if (panelId === "system" || panelId === "recent") {
    return <HostedSidePanel panelId={panelId} />;
  }
  // 보조 모니터의 작업 판과 활동 기록 판(UI-11)
  if (panelId === "side_jobs" || panelId === "side_activity") {
    return <HostedSideMonitorPanel panelId={panelId} />;
  }
  if (panelId === "chat") {
    return <HostedChatPanel />;
  }
  if (panelId === "dock") {
    return <HostedDock />;
  }
  if (panelId === "notices") {
    return <HostedNotices />;
  }
  return <HostedFloat />;
}
