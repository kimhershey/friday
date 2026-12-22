/**
 * @file HostedChatPanel.tsx
 * @description 대화 판을 작은 창 가득 그립니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedChatPanel
 *
 * 넓혀 보는지는 창의 모양과 함께 기억하고 다른 판의 창에 알립니다(처음 자리의 시스템 판과 최근 수행 판이 자리를 내줌).
 * 기능 창의 단추가 대신 적어 달라고 한 말은 창끼리의 소식으로 받습니다.
 * 창의 크기는 내용의 크기라, 메시지 목록의 높이 한도는 모니터의 크기와 위에 놓인 판들의 높이에서 셉니다.
 * 제목 줄의 단추로 접고, 오른쪽 아래 모서리를 끌어 크기를 바꿉니다(UX-02). 넓혀 보거나 접은 동안에는
 * 끌어서 정한 크기를 쓰지 않고, 크기를 바꾸는 손잡이도 그리지 않습니다.
 */

"use client";

import { useCallback, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";

import { HostedFrame, type HostedFrameResize } from "@/common/components/hosted-frame/HostedFrame";
import { PanelFoldContext } from "@/common/components/panel/PanelFoldContext";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import { useBusNews, useBusState, usePublishedState } from "@/common/hooks/useWindowBus";
import { CHAT_EXPANDED_TOPIC, CHAT_REQUEST_TOPIC, stackHeightTopic } from "@/common/lib/windowBus";
import { ApprovalInline } from "@/features/approval/components/approval-inline/ApprovalInline";
import { useApprovals } from "@/features/approval/hooks/useApprovals";
import { APPROVALS_EVENT } from "@/features/approval/services/approvalClient";
import type { ApprovalDecision } from "@/features/approval/types/approval";
import { ChatPanel } from "@/features/chat/components/chat-panel/ChatPanel";
import type { ChatExpansion, ChatRequest } from "@/features/chat/types/chat";
import { useHostedPanelShape } from "@/features/hud/hooks/useHostedPanelShape";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import {
  CHAT_MIN_SIZE,
  PANEL_HOMES,
  chatFrameSize,
  parseChatRequest,
  parseStackHeight,
  resizeRoom,
} from "@/features/hud/lib/hostedPanels";
import type { StatusStreamTaps } from "@/features/voice-status/hooks/useVoiceStatus";

import styles from "./HostedPanels.module.css";

const PANEL_ID = "chat";
const SYSTEM_HEIGHT_TOPIC = stackHeightTopic("system");
const RECENT_HEIGHT_TOPIC = stackHeightTopic("recent");

/**
 * 대화 판을 그립니다.
 * @returns {ReactNode} 작은 창 가득 그린 대화 판
 */
export function HostedChatPanel(): ReactNode {
  // 글로 시킨 일의 승인 요청은 대화 판 안에도 보입니다. 목록은 상태 스트림으로 옵니다.
  const approvals = useApprovals();
  const { receive: receiveApprovals, reset: resetApprovals } = approvals;
  const taps = useMemo<StatusStreamTaps>(
    () => ({ events: { [APPROVALS_EVENT]: receiveApprovals }, onDown: resetApprovals }),
    [receiveApprovals, resetApprovals],
  );
  const presence = useHostedStream(taps);
  const places = useHostedPlaces();
  const shape = useHostedPanelShape(PANEL_ID);
  const screen = useAvailableScreen();
  // 넓혀 보는지는 창의 모양과 함께 기억해, 프라이데이를 다시 켜도 넓혀 둔 채로 뜹니다.
  const { isExpanded, setExpanded } = shape;
  usePublishedState(CHAT_EXPANDED_TOPIC, { isExpanded });

  // 기능 창의 단추가 대화 판에 대신 적어 달라고 한 말(예: 저장된 절차의 실행).
  const [request, setRequest] = useState<ChatRequest | null>(null);
  const requestCountRef = useRef(0);
  const takeRequest = useCallback((value: unknown): void => {
    const asked = parseChatRequest(value);
    if (asked === null) {
      return;
    }
    requestCountRef.current += 1;
    setRequest({ id: requestCountRef.current, text: asked.text });
  }, []);
  useBusNews(CHAT_REQUEST_TOPIC, takeRequest);
  const clearRequest = useCallback((): void => setRequest(null), []);

  // 처음 자리의 쌓음에서 위에 놓인 판들이 차지하는 높이.
  const systemHeight = useBusState(SYSTEM_HEIGHT_TOPIC, parseStackHeight)?.height ?? 0;
  const recentHeight = useBusState(RECENT_HEIGHT_TOPIC, parseStackHeight)?.height ?? 0;

  const place = places.placeOf(PANEL_ID);
  const isAtHome = place === null;
  const heightAbove = systemHeight + recentHeight;
  const size = chatFrameSize({ screen, isExpanded, isAtHome, heightAbove });

  // 끌어서 정한 크기는 넓혀 보지도 접지도 않은 동안에만 씁니다. 접으면 고른 너비만 남깁니다.
  const chosen = isExpanded ? null : shape.size;
  const isSized = chosen !== null && !shape.isFolded;
  const { remember, resizeLabel } = shape;
  const resize = useMemo<HostedFrameResize>(
    () => ({
      min: CHAT_MIN_SIZE,
      max: resizeRoom(screen, isAtHome, heightAbove),
      label: resizeLabel,
      onCommit: remember,
    }),
    [screen, isAtHome, heightAbove, resizeLabel, remember],
  );
  const canResize = !isExpanded && !shape.isFolded;

  const expansion = useMemo<ChatExpansion>(
    () => ({ isExpanded, onToggle: () => setExpanded(!isExpanded) }),
    [isExpanded, setExpanded],
  );
  // 메시지 목록의 높이 한도: 평소에는 화면 높이의 42%(시안)까지, 넓혀 보면 남는 높이를 다 씁니다.
  const listMaxHeight = `min(${Math.round(screen.height * 0.42)}px, 360px)`;
  const chatStyle = isExpanded
    ? undefined
    : ({ "--frd-chat-list-room": listMaxHeight } as CSSProperties);

  const decideApproval = (approvalId: string, decision: ApprovalDecision): void => {
    void approvals.decide(approvalId, decision);
  };
  const approvalCard = (
    <ApprovalInline
      pending={approvals.pending}
      nowMs={approvals.nowMs}
      busyId={approvals.busyId}
      noticeCode={approvals.noticeCode}
      onDecide={decideApproval}
    />
  );

  return (
    <HostedFrame
      frame={{
        name: PANEL_ID,
        home: PANEL_HOMES[PANEL_ID],
        place,
        isReady: places.isLoaded && shape.isLoaded,
        isShown: true,
        takesFocus: false,
      }}
      width={chosen?.width ?? size.width}
      height={isSized ? chosen.height : shape.isFolded ? undefined : size.height}
      maxHeight={isSized || shape.isFolded ? undefined : size.maxHeight}
      isSized={isSized}
      resize={canResize ? resize : undefined}
    >
      <div className={isExpanded ? styles.chatExpanded : styles.chat} style={chatStyle}>
        <PanelFoldContext.Provider value={shape.fold}>
          <ChatPanel
            spokenTurn={presence.voiceTurn}
            onStopSpoken={presence.stopVoice}
            request={request}
            onRequestTaken={clearRequest}
            expansion={expansion}
            aboveComposer={approvalCard}
          />
        </PanelFoldContext.Provider>
      </div>
    </HostedFrame>
  );
}
