/**
 * @file HostedSidePanel.tsx
 * @description 시스템 판이나 최근 수행 판 하나를 작은 창 가득 그립니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedSidePanel
 *
 * 대화 판을 넓혀 보는 동안에는, 처음 자리에 있는 판은 대화 판에 자리를 내주고 감춥니다. 끌어 옮겨 둔 판은 그대로 둡니다.
 * 처음 자리의 쌓음에서 차지하는 높이를 대화 판의 창에 알려, 대화 판이 남은 높이 안에 들게 합니다.
 */

"use client";

import { useCallback, useState, type ReactNode } from "react";

import { HostedFrame } from "@/common/components/hosted-frame/HostedFrame";
import { useBusState, usePublishedState } from "@/common/hooks/useWindowBus";
import { CHAT_EXPANDED_TOPIC, readBusFlag, stackHeightTopic } from "@/common/lib/windowBus";
import { RecentActivityPanel } from "@/features/activity/components/recent-activity-panel/RecentActivityPanel";
import { SystemPanel } from "@/features/hud/components/system-panel/SystemPanel";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import { PANEL_HOMES, SIDE_PANEL_WIDTH, STACK_GAP } from "@/features/hud/lib/hostedPanels";

type HostedSidePanelProps = {
  /** 그릴 판 */
  panelId: "system" | "recent";
};

/** 대화 판을 넓혀 보는지 읽습니다. */
function parseChatExpanded(value: unknown): boolean | null {
  return readBusFlag(value, "isExpanded");
}

/**
 * 시스템 판이나 최근 수행 판을 그립니다.
 * @param {HostedSidePanelProps} props - 그릴 판
 * @returns {ReactNode} 작은 창 가득 그린 판
 */
export function HostedSidePanel({ panelId }: HostedSidePanelProps): ReactNode {
  useHostedStream();
  const places = useHostedPlaces();
  const isChatExpanded = useBusState(CHAT_EXPANDED_TOPIC, parseChatExpanded) === true;
  const [height, setHeight] = useState(0);
  const takeSize = useCallback((size: { height: number }): void => setHeight(size.height), []);

  const place = places.placeOf(panelId);
  const isAtHome = place === null;
  const isShown = !(isChatExpanded && isAtHome);
  // 쌓음에서 빠졌으면(감췄거나 옮겼으면) 아래의 판은 이 판의 높이를 셈하지 않습니다.
  const stackHeight = isAtHome && height > 0 ? height + STACK_GAP : 0;
  usePublishedState(stackHeightTopic(panelId), { height: stackHeight });

  return (
    <HostedFrame
      frame={{
        name: panelId,
        home: PANEL_HOMES[panelId],
        place,
        isReady: places.isLoaded,
        isShown,
        takesFocus: false,
        onSize: takeSize,
      }}
      width={SIDE_PANEL_WIDTH}
    >
      {panelId === "system" ? <SystemPanel /> : <RecentActivityPanel />}
    </HostedFrame>
  );
}
