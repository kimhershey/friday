/**
 * @file HostedSidePanel.tsx
 * @description 시스템 판이나 최근 수행 판 하나를 작은 창 가득 그립니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedSidePanel
 *
 * 대화 판을 넓혀 보는 동안에는, 처음 자리에 있는 판은 대화 판에 자리를 내주고 감춥니다. 끌어 옮겨 둔 판은 그대로 둡니다.
 * 처음 자리의 쌓음에서 차지하는 높이를 대화 판의 창에 알려, 대화 판이 남은 높이 안에 들게 합니다.
 * 제목 줄의 단추로 접고, 오른쪽 아래 모서리를 끌어 크기를 바꿉니다(UX-02). 접은 동안에는 크기를 바꾸지 않습니다.
 */

"use client";

import { useCallback, useMemo, useState, type ReactNode } from "react";

import { HostedFrame, type HostedFrameResize } from "@/common/components/hosted-frame/HostedFrame";
import { PanelFoldContext } from "@/common/components/panel/PanelFoldContext";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import { useBusState, usePublishedState } from "@/common/hooks/useWindowBus";
import { CHAT_EXPANDED_TOPIC, readBusFlag, stackHeightTopic } from "@/common/lib/windowBus";
import { RecentActivityPanel } from "@/features/activity/components/recent-activity-panel/RecentActivityPanel";
import { SystemPanel } from "@/features/hud/components/system-panel/SystemPanel";
import { useHostedPanelShape } from "@/features/hud/hooks/useHostedPanelShape";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import {
  PANEL_HOMES,
  SIDE_PANEL_MIN_SIZE,
  SIDE_PANEL_WIDTH,
  STACK_GAP,
  parseStackHeight,
  resizeRoom,
} from "@/features/hud/lib/hostedPanels";

const SYSTEM_HEIGHT_TOPIC = stackHeightTopic("system");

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
  const shape = useHostedPanelShape(panelId);
  const screen = useAvailableScreen();
  const isChatExpanded = useBusState(CHAT_EXPANDED_TOPIC, parseChatExpanded) === true;
  const [height, setHeight] = useState(0);
  const takeSize = useCallback((size: { height: number }): void => setHeight(size.height), []);

  const place = places.placeOf(panelId);
  const isAtHome = place === null;
  const isShown = !(isChatExpanded && isAtHome);
  // 옮긴 판도 쌓음의 제 칸은 지킵니다(창을 띄운 쪽의 place_panels와 같음). 한 판을 옮겨도 아래의 판이
  // 빈 칸으로 올라가지 않게, 아래의 판은 이 판의 높이를 그대로 셈합니다. 감췄으면(높이 0) 셈하지 않습니다.
  const stackHeight = height > 0 ? height + STACK_GAP : 0;
  usePublishedState(stackHeightTopic(panelId), { height: stackHeight });

  // 최근 수행 판은 처음 자리에서 시스템 판 아래에 놓이므로, 키울 수 있는 높이에서 그만큼을 뺍니다.
  const systemHeight = useBusState(SYSTEM_HEIGHT_TOPIC, parseStackHeight)?.height ?? 0;
  const heightAbove = panelId === "recent" ? systemHeight : 0;
  const { remember, resizeLabel } = shape;
  const resize = useMemo<HostedFrameResize>(
    () => ({
      min: SIDE_PANEL_MIN_SIZE,
      max: resizeRoom(screen, isAtHome, heightAbove),
      label: resizeLabel,
      onCommit: remember,
    }),
    [screen, isAtHome, heightAbove, resizeLabel, remember],
  );
  // 접으면 고른 너비만 남기고 높이는 제목 줄을 따릅니다.
  const isSized = shape.size !== null && !shape.isFolded;

  return (
    <HostedFrame
      frame={{
        name: panelId,
        home: PANEL_HOMES[panelId],
        place,
        isReady: places.isLoaded && shape.isLoaded,
        isShown,
        takesFocus: false,
        onSize: takeSize,
      }}
      width={shape.size?.width ?? SIDE_PANEL_WIDTH}
      height={isSized ? shape.size?.height : undefined}
      isSized={isSized}
      resize={shape.isFolded ? undefined : resize}
    >
      <PanelFoldContext.Provider value={shape.fold}>
        {panelId === "system" ? <SystemPanel /> : <RecentActivityPanel />}
      </PanelFoldContext.Provider>
    </HostedFrame>
  );
}
