/**
 * @file HostedSideMonitorPanel.tsx
 * @description 보조 모니터의 작업 판이나 활동 기록 판 하나를 작은 창 가득 그립니다(UI-11, UX-01~03).
 * @module features/hud/components/hosted-panels/HostedSideMonitorPanel
 *
 * 주 모니터의 시스템 판, 최근 수행 판과 같게 제목 줄을 잡아 끌어 옮기고, 제목 줄의 단추로 접고, 오른쪽 아래
 * 모서리를 끌어 크기를 바꿉니다. 자리와 모양은 기억해 두었다가 다음에 띄울 때 그대로 씁니다.
 * 최대화 모드에서, 설정에서 보조 모니터에 판을 띄우기로 골랐을 때만 보입니다.
 */

"use client";

import { useMemo, type ReactNode } from "react";

import { HostedFrame, type HostedFrameResize } from "@/common/components/hosted-frame/HostedFrame";
import { Panel } from "@/common/components/panel/Panel";
import { PanelFoldContext } from "@/common/components/panel/PanelFoldContext";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import type { SideMonitorPanelId } from "@/common/lib/screenView";
import { ActivityWindowBody } from "@/features/activity/components/activity-window/ActivityWindowBody";
import { useHostedPanelShape } from "@/features/hud/hooks/useHostedPanelShape";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import {
  SIDE_MONITOR_PANEL_WIDTHS,
  SIDE_PANEL_MIN_SIZE,
  resizeRoom,
  sideMonitorHome,
  sideMonitorPanelMaxHeight,
} from "@/features/hud/lib/hostedPanels";
import { JobsWindowBody } from "@/features/jobs/components/jobs-window/JobsWindowBody";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HostedSideMonitorPanel.module.css";

/** 판마다 제목을 가리키는 이름 */
const TITLE_IDS: Readonly<Record<SideMonitorPanelId, string>> = {
  side_jobs: "side-jobs-panel-title",
  side_activity: "side-activity-panel-title",
};

type HostedSideMonitorPanelProps = {
  /** 그릴 판 */
  panelId: SideMonitorPanelId;
};

/**
 * 보조 모니터의 작업 판이나 활동 기록 판을 그립니다.
 * @param {HostedSideMonitorPanelProps} props - 그릴 판
 * @returns {ReactNode} 작은 창 가득 그린 판
 */
export function HostedSideMonitorPanel({ panelId }: HostedSideMonitorPanelProps): ReactNode {
  const { strings } = useLocale();
  const presence = useHostedStream();
  const places = useHostedPlaces();
  const shape = useHostedPanelShape(panelId);
  const screen = useAvailableScreen();

  // 판은 최대화 모드에서, 설정에서 판을 고른 때에만 그립니다. 고른 것을 듣기 전에는 그리지 않습니다.
  const isMaximized = presence.screenMode === "maximized";
  const isShown = isMaximized && presence.secondaryView === "panels";

  // 처음 자리에서는 모니터의 위아래 여백 안에서, 옮긴 자리에서는 모니터 안에서 키우고 늘어납니다.
  const place = places.placeOf(panelId);
  const isAtHome = place === null;
  const room = useMemo(() => resizeRoom(screen, isAtHome, 0), [screen, isAtHome]);
  const { remember, resizeLabel } = shape;
  const resize = useMemo<HostedFrameResize>(
    () => ({
      min: SIDE_PANEL_MIN_SIZE,
      max: room,
      label: resizeLabel,
      onCommit: remember,
    }),
    [room, resizeLabel, remember],
  );
  // 접으면 고른 너비만 남기고 높이는 제목 줄을 따릅니다.
  const isSized = shape.size !== null && !shape.isFolded;

  const items = strings.hud.menu.items;
  const isJobs = panelId === "side_jobs";
  const title = isJobs ? items.jobs.name : items.activity.name;

  return (
    <HostedFrame
      frame={{
        name: panelId,
        home: sideMonitorHome(panelId, screen.width),
        place,
        isReady: places.isLoaded && shape.isLoaded,
        isShown,
        takesFocus: false,
      }}
      width={shape.size?.width ?? SIDE_MONITOR_PANEL_WIDTHS[panelId]}
      height={isSized ? shape.size?.height : undefined}
      maxHeight={sideMonitorPanelMaxHeight(room.height, isSized)}
      isSized={isSized}
      resize={shape.isFolded ? undefined : resize}
    >
      <PanelFoldContext.Provider value={shape.fold}>
        <Panel titleId={TITLE_IDS[panelId]} title={title}>
          <div className={styles.body}>{isJobs ? <JobsWindowBody /> : <ActivityWindowBody />}</div>
        </Panel>
      </PanelFoldContext.Provider>
    </HostedFrame>
  );
}
