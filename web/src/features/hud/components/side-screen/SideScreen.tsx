/**
 * @file SideScreen.tsx
 * @description 보조 모니터의 화면 — 설정에서 고른 대로 작업과 활동 기록의 판, 조작 중인 창의 표시를 그립니다(UI-11).
 * @module features/hud/components/side-screen/SideScreen
 *
 * 호스트 에이전트가 주 모니터 다음의 모니터에 띄우는 투명한 창 안에서만 엽니다(`/?view=side`).
 * 판은 화면의 가장자리에 놓이고, 판 밖의 클릭은 아래 창으로 넘어갑니다(UI-15).
 * 마크와 대화 판은 주 모니터에만 있습니다. 막은 상태 표시 화면의 창이 따로 덮습니다.
 * 판마다 창을 따로 띄울 때는 판을 판의 창(HostedSecondaryPanel)이 그리므로, 여기서는 조작 중인 창의 표시만 그립니다(`/?view=sidemark`).
 */

"use client";

import { useMemo, type ReactNode } from "react";

import { Panel } from "@/common/components/panel/Panel";
import { UI_SETTINGS_EVENT } from "@/common/theme/uiSettings";
import { useUiSettingsReceiver } from "@/common/theme/useUiSettingsReceiver";
import { ActivityWindowBody } from "@/features/activity/components/activity-window/ActivityWindowBody";
import { JobsWindowBody } from "@/features/jobs/components/jobs-window/JobsWindowBody";
import { OperatingWindowMark } from "@/features/operating-mark/components/operating-window-mark/OperatingWindowMark";
import { useOperatingMark } from "@/features/operating-mark/hooks/useOperatingMark";
import { OPERATING_EVENT } from "@/features/operating-mark/types/operatingMark";
import {
  useVoiceStatus,
  type StatusStreamTaps,
} from "@/features/voice-status/hooks/useVoiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SideScreen.module.css";

const JOBS_TITLE_ID = "side-jobs-panel-title";
const ACTIVITY_TITLE_ID = "side-activity-panel-title";

type SideScreenProps = {
  /** 작업 판과 활동 기록 판을 이 화면이 그릴지. 판을 따로 띄운 창이 그릴 때는 끕니다. 적지 않으면 그립니다. */
  hasPanels?: boolean;
};

/**
 * 보조 모니터의 화면을 그립니다.
 * @param {SideScreenProps} props - 판을 이 화면이 그릴지
 * @returns {ReactNode} 조작 중인 창의 표시와, 판을 고른 때의 작업 판과 활동 기록 판
 */
export function SideScreen({ hasPanels = true }: SideScreenProps): ReactNode {
  const { strings } = useLocale();
  const receiveUiSettings = useUiSettingsReceiver();
  const operating = useOperatingMark();
  const { receive: receiveOperating, reset: resetOperating } = operating;
  // 조작 중인 창과 다른 창에서 바꾼 화면 설정은 음성 상태와 같은 스트림으로 옵니다. 이 창은 오래 떠 있어 다시 열리지 않습니다.
  const streamTaps = useMemo<StatusStreamTaps>(
    () => ({
      events: { [OPERATING_EVENT]: receiveOperating, [UI_SETTINGS_EVENT]: receiveUiSettings },
      onDown: resetOperating,
    }),
    [receiveOperating, receiveUiSettings, resetOperating],
  );
  const presence = useVoiceStatus(streamTaps);
  const items = strings.hud.menu.items;
  // 판은 최대화 모드에서, 설정에서 판을 고른 때에만 그립니다. 고른 것을 듣기 전에는 그리지 않습니다.
  const isMaximized = presence.screenMode === "maximized";
  const showsPanels = hasPanels && isMaximized && presence.secondaryView === "panels";

  return (
    <main className={styles.screen}>
      <OperatingWindowMark target={operating.target} />
      {showsPanels && (
        <>
          <div className={styles.jobsSlot}>
            <Panel titleId={JOBS_TITLE_ID} title={items.jobs.name}>
              <div className={styles.body}>
                <JobsWindowBody />
              </div>
            </Panel>
          </div>
          <div className={styles.activitySlot}>
            <Panel titleId={ACTIVITY_TITLE_ID} title={items.activity.name}>
              <div className={styles.body}>
                <ActivityWindowBody />
              </div>
            </Panel>
          </div>
        </>
      )}
    </main>
  );
}
