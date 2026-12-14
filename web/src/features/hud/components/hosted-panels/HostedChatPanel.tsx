/**
 * @file HostedChatPanel.tsx
 * @description 대화 판을 작은 창 가득 그립니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedChatPanel
 *
 * 넓혀 보는지는 이 창이 쥐고 다른 판의 창에 알립니다(처음 자리의 시스템 판과 최근 수행 판이 자리를 내줌).
 * 기능 창의 단추가 대신 적어 달라고 한 말은 창끼리의 소식으로 받습니다.
 * 창의 크기는 내용의 크기라, 메시지 목록의 높이 한도는 모니터의 크기와 위에 놓인 판들의 높이에서 셉니다.
 */

"use client";

import { useCallback, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";

import { HostedFrame } from "@/common/components/hosted-frame/HostedFrame";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import { useBusNews, useBusState, usePublishedState } from "@/common/hooks/useWindowBus";
import { CHAT_EXPANDED_TOPIC, CHAT_REQUEST_TOPIC, stackHeightTopic } from "@/common/lib/windowBus";
import { ChatPanel } from "@/features/chat/components/chat-panel/ChatPanel";
import type { ChatExpansion, ChatRequest } from "@/features/chat/types/chat";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import {
  PANEL_HOMES,
  chatFrameSize,
  parseChatRequest,
  parseStackHeight,
} from "@/features/hud/lib/hostedPanels";

import styles from "./HostedPanels.module.css";

const PANEL_ID = "chat";
const SYSTEM_HEIGHT_TOPIC = stackHeightTopic("system");
const RECENT_HEIGHT_TOPIC = stackHeightTopic("recent");

/**
 * 대화 판을 그립니다.
 * @returns {ReactNode} 작은 창 가득 그린 대화 판
 */
export function HostedChatPanel(): ReactNode {
  const presence = useHostedStream();
  const places = useHostedPlaces();
  const screen = useAvailableScreen();
  const [isExpanded, setIsExpanded] = useState(false);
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
  const size = chatFrameSize({
    screen,
    isExpanded,
    isAtHome: place === null,
    heightAbove: systemHeight + recentHeight,
  });
  const expansion = useMemo<ChatExpansion>(
    () => ({ isExpanded, onToggle: () => setIsExpanded((current) => !current) }),
    [isExpanded],
  );
  // 메시지 목록의 높이 한도: 평소에는 화면 높이의 42%(시안)까지, 넓혀 보면 남는 높이를 다 씁니다.
  const listMaxHeight = `min(${Math.round(screen.height * 0.42)}px, 360px)`;
  const chatStyle = isExpanded
    ? undefined
    : ({ "--frd-chat-list-max-height": listMaxHeight } as CSSProperties);

  return (
    <HostedFrame
      frame={{
        name: PANEL_ID,
        home: PANEL_HOMES[PANEL_ID],
        place,
        isReady: places.isLoaded,
        isShown: true,
        takesFocus: false,
      }}
      width={size.width}
      height={size.height}
      maxHeight={size.maxHeight}
    >
      <div className={isExpanded ? styles.chatExpanded : styles.chat} style={chatStyle}>
        <ChatPanel
          spokenTurn={presence.voiceTurn}
          onStopSpoken={presence.stopVoice}
          request={request}
          onRequestTaken={clearRequest}
          expansion={expansion}
        />
      </div>
    </HostedFrame>
  );
}
