/**
 * @file HostedNotices.tsx
 * @description 알림 판(HD-06)과 승인 판(HD-05)을 작은 창 가득 그립니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedNotices
 *
 * 보일 카드가 없으면 창을 띄우지 않습니다. 승인과 권한 창이 열려 있는 동안에는 같은 요청을 겹쳐 보이지 않도록
 * 승인 판을 그리지 않습니다(어느 창이 열렸는지는 메뉴와 기능 창의 창이 알려 줍니다).
 */

"use client";

import { useMemo, type ReactNode } from "react";

import { HostedFrame } from "@/common/components/hosted-frame/HostedFrame";
import { useBusState } from "@/common/hooks/useWindowBus";
import { OPEN_WINDOW_TOPIC } from "@/common/lib/windowBus";
import { ApprovalPanel } from "@/features/approval/components/approval-panel/ApprovalPanel";
import { useApprovals } from "@/features/approval/hooks/useApprovals";
import { APPROVALS_EVENT } from "@/features/approval/services/approvalClient";
import type { ApprovalDecision } from "@/features/approval/types/approval";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import { NOTICES_WIDTH, PANEL_HOMES, parseOpenWindow } from "@/features/hud/lib/hostedPanels";
import { NoticePanel } from "@/features/notice/components/notice-panel/NoticePanel";
import { useNotices } from "@/features/notice/hooks/useNotices";
import {
  ALARMS_EVENT,
  SCHEDULE_RESULTS_EVENT,
  SPEECH_OUTPUT_EVENT,
} from "@/features/notice/types/notice";
import type { StatusStreamTaps } from "@/features/voice-status/hooks/useVoiceStatus";

import styles from "./HostedPanels.module.css";

const PANEL_ID = "notices";

/**
 * 알림 판과 승인 판을 그립니다.
 * @returns {ReactNode} 작은 창 가득 그린 카드들. 보일 것이 없으면 창이 뜨지 않습니다.
 */
export function HostedNotices(): ReactNode {
  const approvals = useApprovals();
  const { receive: receiveApprovals, reset: resetApprovals } = approvals;
  const notices = useNotices();
  const { receiveRinging, receiveResults, receiveSpeechOutput, reset: resetNotices } = notices;
  // 승인 요청의 목록, 울리는 알람과 알림, 예약의 결과, 음성을 만들 수 있는지는 상태 스트림으로 옵니다.
  const taps = useMemo<StatusStreamTaps>(
    () => ({
      events: {
        [APPROVALS_EVENT]: receiveApprovals,
        [ALARMS_EVENT]: receiveRinging,
        [SCHEDULE_RESULTS_EVENT]: receiveResults,
        [SPEECH_OUTPUT_EVENT]: receiveSpeechOutput,
      },
      onDown: () => {
        resetApprovals();
        resetNotices();
      },
    }),
    [
      receiveApprovals,
      receiveResults,
      receiveRinging,
      receiveSpeechOutput,
      resetApprovals,
      resetNotices,
    ],
  );
  useHostedStream(taps);
  const places = useHostedPlaces();
  const openWindow = useBusState(OPEN_WINDOW_TOPIC, parseOpenWindow)?.window ?? null;
  const showsApprovalPanel = openWindow !== "approvals";

  const decideApproval = (approvalId: string, decision: ApprovalDecision): void => {
    void approvals.decide(approvalId, decision);
  };

  return (
    <HostedFrame
      frame={{
        name: PANEL_ID,
        home: PANEL_HOMES[PANEL_ID],
        place: places.placeOf(PANEL_ID),
        isReady: places.isLoaded,
        isShown: true,
        takesFocus: false,
      }}
      width={NOTICES_WIDTH}
      hasGrip
    >
      <div className={styles.notices}>
        <div className={styles.noticeSlot}>
          <NoticePanel notices={notices} />
        </div>
        {showsApprovalPanel && (
          <div className={styles.approvalSlot}>
            <ApprovalPanel
              pending={approvals.pending}
              nowMs={approvals.nowMs}
              busyId={approvals.busyId}
              noticeCode={approvals.noticeCode}
              onDecide={decideApproval}
            />
          </div>
        )}
      </div>
    </HostedFrame>
  );
}
