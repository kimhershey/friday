/**
 * @file HostedSecondaryPanel.tsx
 * @description 보조 모니터의 작업 판이나 활동 기록 판 하나를 작은 창 가득 그립니다(UI-11, UX-02).
 * @module features/hud/components/hosted-panels/HostedSecondaryPanel
 *
 * 판마다 창을 따로 띄울 때, 보조 모니터의 판도 주 모니터의 판처럼 저마다 창으로 띄웁니다. 그래서 제목 줄을 잡아
 * 끌어 옮기고(다른 모니터로도), 제목 줄의 단추로 접고, 오른쪽 아래 모서리를 끌어 크기를 바꿉니다.
 * 창을 띄울지(최대화 모드인지, 보조 모니터에 판을 띄우기로 골랐는지)는 창을 띄운 쪽(호스트 에이전트)이 정합니다.
 * 처음 자리는 보조 모니터의 왼쪽 위(작업)와 오른쪽 위(활동 기록)이고, 창을 띄운 쪽이 그 모니터에서 잽니다.
 */

"use client";

import { useCallback, useMemo, type ReactNode } from "react";

import { HostedFrame, type HostedFrameResize } from "@/common/components/hosted-frame/HostedFrame";
import { Panel } from "@/common/components/panel/Panel";
import { PanelFoldContext } from "@/common/components/panel/PanelFoldContext";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import { readHostWindow } from "@/common/lib/hostWindow";
import type { SidePanelId } from "@/common/lib/screenView";
import { ActivityWindowBody } from "@/features/activity/components/activity-window/ActivityWindowBody";
import { useHostedPanelShape } from "@/features/hud/hooks/useHostedPanelShape";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import {
  PANEL_HOMES,
  SIDE_PANEL_MIN_SIZE,
  resizeRoom,
  secondaryFrameSize,
} from "@/features/hud/lib/hostedPanels";
import { JobsWindowBody } from "@/features/jobs/components/jobs-window/JobsWindowBody";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HostedPanels.module.css";

type HostedSecondaryPanelProps = {
  /** 그릴 판 */
  panelId: SidePanelId;
};

/**
 * 보조 모니터의 작업 판이나 활동 기록 판을 그립니다.
 * @param {HostedSecondaryPanelProps} props - 그릴 판
 * @returns {ReactNode} 작은 창 가득 그린 판
 */
export function HostedSecondaryPanel({ panelId }: HostedSecondaryPanelProps): ReactNode {
  const { strings } = useLocale();
  useHostedStream();
  const places = useHostedPlaces();
  const shape = useHostedPanelShape(panelId);
  const screen = useAvailableScreen();

  const place = places.placeOf(panelId);
  const isAtHome = place === null;
  const initial = secondaryFrameSize(panelId, screen);
  /*
   * 처음 자리의 활동 기록 판은 오른쪽 가장자리에 붙어 있어, 넓히면 왼쪽으로 자랍니다. 모서리가 마우스를 따라오도록
   * 크기를 바꾸기 전에 지금 자리를 옮긴 자리로 붙박아 둡니다(창을 띄운 쪽에 0만큼 옮겨 달라고 함). 기능 창과 같습니다.
   */
  const isRightAligned = PANEL_HOMES[panelId].align === "right";
  const pin = useCallback((): void => {
    if (isAtHome && isRightAligned) {
      readHostWindow(window)?.nudge(0, 0);
    }
  }, [isAtHome, isRightAligned]);
  const { remember, resizeLabel } = shape;
  const resize = useMemo<HostedFrameResize>(
    () => ({
      min: SIDE_PANEL_MIN_SIZE,
      max: resizeRoom(screen, isAtHome, 0),
      label: resizeLabel,
      onStart: pin,
      onCommit: remember,
    }),
    [screen, isAtHome, resizeLabel, pin, remember],
  );
  // 접으면 고른 너비만 남기고 높이는 제목 줄을 따릅니다.
  const isSized = shape.size !== null && !shape.isFolded;

  const isJobs = panelId === "side_jobs";
  const items = strings.hud.menu.items;
  const title = isJobs ? items.jobs.name : items.activity.name;

  return (
    <HostedFrame
      frame={{
        name: panelId,
        home: PANEL_HOMES[panelId],
        place,
        isReady: places.isLoaded && shape.isLoaded,
        isShown: true,
        takesFocus: false,
      }}
      width={shape.size?.width ?? initial.width}
      height={isSized ? shape.size?.height : undefined}
      maxHeight={isSized ? undefined : initial.maxHeight}
      isSized={isSized}
      resize={shape.isFolded ? undefined : resize}
    >
      <PanelFoldContext.Provider value={shape.fold}>
        <Panel titleId={`${panelId}-panel-title`} title={title}>
          <div className={styles.secondaryBody}>
            {isJobs ? <JobsWindowBody /> : <ActivityWindowBody />}
          </div>
        </Panel>
      </PanelFoldContext.Provider>
    </HostedFrame>
  );
}
