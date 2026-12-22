/**
 * @file HudScreen.tsx
 * @description 주 화면(HD-03)의 틀 — 막과 가운데 마크 위에 판들을 놓고, 메뉴와 기능 창을 띄웁니다.
 * @module features/hud/components/hud-screen/HudScreen
 *
 * 왼쪽에 시스템 판, 최근 수행 판, 대화 판, 오른쪽 위에 메뉴와 최소화 단추가 있습니다. 최소화·음성 모드에서는 판을
 * 감추고 호출된 동안에만 막과 마크를 보입니다(UI-13). 판은 감추기만 하므로 하던 대화는 끊기지 않습니다.
 * 대화 판을 넓혀 보면 시스템 판과 최근 수행 판을 감추고 대화 판이 왼쪽 열을 다 씁니다.
 * 승인을 기다리는 요청이 있으면 마크의 오른쪽에 승인 판(HD-05)을 띄웁니다. 승인 판은 기능 창보다 위에
 * 놓여 가려지지 않고, 같은 요청을 보이는 승인과 권한 창이 열려 있는 동안에는 띄우지 않습니다.
 * 울리는 알람과 알림, 예약을 수행한 결과는 오른쪽 위의 알림 판(HD-06)에 카드로 쌓고, 승인 판은 그 아래로 밀립니다.
 * 프라이데이가 방금 다룬 창에는 막 위, 판 아래에 테두리와 꼬리표를 그립니다(UI-16).
 * 말로 기능 창을 열거나 닫으라고 하면 상태 스트림의 알림을 받아 그 창을 열고 닫습니다(UI-17).
 * 작업 단계는 해당 구현 단계에서 이 틀에 더합니다.
 */

"use client";

import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/common/components/icon/Icon";
import { UI_SETTINGS_EVENT } from "@/common/theme/uiSettings";
import { useUiSettingsReceiver } from "@/common/theme/useUiSettingsReceiver";
import { RecentActivityPanel } from "@/features/activity/components/recent-activity-panel/RecentActivityPanel";
import { ApprovalInline } from "@/features/approval/components/approval-inline/ApprovalInline";
import { ApprovalPanel } from "@/features/approval/components/approval-panel/ApprovalPanel";
import { useApprovals } from "@/features/approval/hooks/useApprovals";
import type { ApprovalDecision } from "@/features/approval/types/approval";
import { APPROVALS_EVENT } from "@/features/approval/services/approvalClient";
import { ChatPanel } from "@/features/chat/components/chat-panel/ChatPanel";
import type { ChatExpansion, ChatRequest } from "@/features/chat/types/chat";
import { HudWindows } from "@/features/hud/components/hud-windows/HudWindows";
import { useWindowPositions } from "@/features/hud/hooks/useWindowPositions";
import { applyWindowCommand, parseWindowCommand } from "@/features/hud/lib/windowCommand";
import { WINDOW_EVENT, type OpenWindow } from "@/features/hud/types/windows";
import { SystemPanel } from "@/features/hud/components/system-panel/SystemPanel";
import { NoticePanel } from "@/features/notice/components/notice-panel/NoticePanel";
import { useNotices } from "@/features/notice/hooks/useNotices";
import {
  ALARMS_EVENT,
  SCHEDULE_RESULTS_EVENT,
  SPEECH_OUTPUT_EVENT,
} from "@/features/notice/types/notice";
import { OperatingWindowMark } from "@/features/operating-mark/components/operating-window-mark/OperatingWindowMark";
import { useOperatingMark } from "@/features/operating-mark/hooks/useOperatingMark";
import { OPERATING_EVENT } from "@/features/operating-mark/types/operatingMark";
import { VoiceStage } from "@/features/voice-status/components/voice-stage/VoiceStage";
import {
  useVoiceStatus,
  type StatusStreamTaps,
} from "@/features/voice-status/hooks/useVoiceStatus";
import type { SecondaryViewControl } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HudScreen.module.css";

type HudScreenProps = {
  /** 호스트 에이전트의 투명한 창 안에 그리는지. 켜면 문서의 바탕을 비워 뒤의 창이 막 너머로 비칩니다(UI-13). */
  isWindowed?: boolean;
};

/**
 * 주 화면의 틀을 그립니다.
 * @param {HudScreenProps} props - 투명한 창 안에 그리는지
 * @returns {ReactNode} 주 화면
 */
export function HudScreen({ isWindowed = false }: HudScreenProps): ReactNode {
  const { strings } = useLocale();
  const [openWindow, setOpenWindow] = useState<OpenWindow>(null);
  // 기능 창의 단추가 대화 판에 대신 적어 달라고 한 말(예: 저장된 절차의 실행).
  const [chatRequest, setChatRequest] = useState<ChatRequest | null>(null);
  const chatRequestCountRef = useRef(0);
  // 대화 판을 넓혀 보는지. 넓히면 왼쪽 열의 다른 판을 감추고 대화 판이 그 자리를 씁니다.
  const [isChatExpanded, setIsChatExpanded] = useState(false);
  const approvals = useApprovals();
  const { receive: receiveApprovals, reset: resetApprovals } = approvals;
  const receiveUiSettings = useUiSettingsReceiver();
  const operating = useOperatingMark();
  const { receive: receiveOperating, reset: resetOperating } = operating;
  const notices = useNotices();
  const { receiveRinging, receiveResults, receiveSpeechOutput, reset: resetNotices } = notices;
  // 말로 기능 창을 열거나 닫으라고 하면 그대로 따릅니다(UI-17). 모양이 다른 알림은 흘려보냅니다.
  const receiveWindowCommand = useCallback((data: unknown): void => {
    const command = parseWindowCommand(data);
    if (command === null) {
      return;
    }
    setOpenWindow((current) => applyWindowCommand(current, command));
  }, []);
  // 승인 요청의 목록, 울리는 알람과 알림, 예약의 결과, 음성을 만들 수 있는지, 조작 중인 창, 다른 창에서 바꾼 화면 설정,
  // 말로 여닫는 기능 창은 음성 상태와 같은 스트림으로 옵니다.
  const streamTaps = useMemo<StatusStreamTaps>(
    () => ({
      events: {
        [APPROVALS_EVENT]: receiveApprovals,
        [ALARMS_EVENT]: receiveRinging,
        [SCHEDULE_RESULTS_EVENT]: receiveResults,
        [SPEECH_OUTPUT_EVENT]: receiveSpeechOutput,
        [OPERATING_EVENT]: receiveOperating,
        [UI_SETTINGS_EVENT]: receiveUiSettings,
        [WINDOW_EVENT]: receiveWindowCommand,
      },
      onDown: () => {
        resetApprovals();
        resetOperating();
        resetNotices();
      },
    }),
    [
      receiveApprovals,
      receiveOperating,
      receiveResults,
      receiveRinging,
      receiveSpeechOutput,
      receiveUiSettings,
      receiveWindowCommand,
      resetApprovals,
      resetNotices,
      resetOperating,
    ],
  );
  const presence = useVoiceStatus(streamTaps);
  const isMinimized = presence.screenMode === "minimized";
  // 승인과 권한 창이 같은 요청을 카드로 보이므로, 그 창이 열려 있으면 승인 판은 겹쳐 띄우지 않습니다.
  const showsApprovalPanel = openWindow !== "approvals";

  // 보조 모니터에 띄울 것은 화면 모드와 같은 스트림으로 오고, 설정 창의 화면 탭에서 바꿉니다(UI-11).
  // 떠 있는 창을 옮긴 자리. 창을 닫았다 열어도, 프라이데이를 다시 띄워도 남습니다(UI-17).
  const windowPlaces = useWindowPositions();
  const secondary = useMemo<SecondaryViewControl>(
    () => ({ view: presence.secondaryView, change: presence.changeSecondaryView }),
    [presence.secondaryView, presence.changeSecondaryView],
  );
  /** 대화 판에 대신 적어 보내고, 답이 보이게 열려 있던 창을 닫습니다. */
  const askChat = useCallback((text: string): void => {
    chatRequestCountRef.current += 1;
    setChatRequest({ id: chatRequestCountRef.current, text });
    setOpenWindow(null);
  }, []);
  const clearChatRequest = useCallback((): void => setChatRequest(null), []);
  const chatExpansion = useMemo<ChatExpansion>(
    () => ({
      isExpanded: isChatExpanded,
      onToggle: () => setIsChatExpanded((current) => !current),
    }),
    [isChatExpanded],
  );
  const minimize = (): void => presence.changeScreenMode("minimized");
  const maximize = (): void => presence.changeScreenMode("maximized");
  const decideApproval = (approvalId: string, decision: ApprovalDecision): void => {
    void approvals.decide(approvalId, decision);
  };
  const screenClass = isWindowed ? `${styles.screen} ${styles.windowed}` : styles.screen;
  const chatSlotClass = isChatExpanded
    ? `${styles.chatSlot} ${styles.chatSlotExpanded}`
    : styles.chatSlot;

  return (
    <main className={screenClass}>
      <div className={styles.stageLayer}>
        <VoiceStage mode={presence.screenMode} status={presence.status} levels={presence.levels} />
        <OperatingWindowMark target={operating.target} />
      </div>

      <div hidden={isMinimized}>
        <div className={styles.leftColumn}>
          <div className={styles.systemSlot} hidden={isChatExpanded}>
            <SystemPanel />
          </div>
          <div className={styles.recentSlot} hidden={isChatExpanded}>
            <RecentActivityPanel />
          </div>
          <div className={chatSlotClass}>
            <ChatPanel
              spokenTurn={presence.voiceTurn}
              onStopSpoken={presence.stopVoice}
              request={chatRequest}
              onRequestTaken={clearChatRequest}
              expansion={chatExpansion}
              aboveComposer={
                <ApprovalInline
                  pending={approvals.pending}
                  nowMs={approvals.nowMs}
                  busyId={approvals.busyId}
                  noticeCode={approvals.noticeCode}
                  onDecide={decideApproval}
                />
              }
            />
          </div>
        </div>
        <div className={styles.rightColumn}>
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
        <HudWindows
          openWindow={openWindow}
          onChangeWindow={setOpenWindow}
          onAskChat={askChat}
          approvals={approvals}
          secondary={secondary}
          windowPlaces={windowPlaces}
          onMinimize={minimize}
        />
      </div>

      {isMinimized && (
        <div className={styles.restore}>
          <button type="button" className={styles.restoreButton} onClick={maximize}>
            <Icon name="expand" />
            {strings.hud.maximizeButton}
          </button>
        </div>
      )}
    </main>
  );
}
