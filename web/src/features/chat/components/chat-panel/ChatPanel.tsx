/**
 * @file ChatPanel.tsx
 * @description 주 화면(HD-03)의 대화 판 — 글로 묻고 답을 생성되는 대로 봅니다.
 * @module features/chat/components/chat-panel/ChatPanel
 *
 * 말로 주고받은 대화도 같은 목록에 바로 나타납니다(UI-01, VO-10).
 */

"use client";

import type { ReactNode } from "react";

import { Panel } from "@/common/components/panel/Panel";
import { pickLabel } from "@/common/lib/pickLabel";
import { ChatComposer } from "@/features/chat/components/chat-composer/ChatComposer";
import { MessageList } from "@/features/chat/components/message-list/MessageList";
import { useConversation } from "@/features/chat/hooks/useConversation";
import type { SpokenTurn } from "@/features/chat/types/chat";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ChatPanel.module.css";

const TITLE_ID = "hud-chat-panel-title";

type ChatPanelProps = {
  /** 말로 시작한 턴의 지금 모습. 없으면 null */
  spokenTurn: SpokenTurn | null;
  /** 프라이데이의 말하기와 답 만들기를 멈춥니다. */
  onStopSpoken: () => void;
};

/**
 * 대화 판을 그립니다.
 * @param {ChatPanelProps} props - 말로 시작한 턴과 그것을 멈추는 함수
 * @returns {ReactNode} 대화 판
 */
export function ChatPanel({ spokenTurn, onStopSpoken }: ChatPanelProps): ReactNode {
  const { strings } = useLocale();
  const { state, isBusy, send, stop, startNew } = useConversation({
    turn: spokenTurn,
    stop: onStopSpoken,
  });
  const labels = strings.chat;
  const isLoading = state.phase === "loading";
  const isAnswering = state.phase === "sending" || state.phase === "streaming";
  const canStartNew = !isBusy && state.messages.length > 0;

  const newConversationButton = (
    <button type="button" className={styles.newButton} disabled={!canStartNew} onClick={startNew}>
      {labels.newConversation}
    </button>
  );

  return (
    <Panel titleId={TITLE_ID} title={labels.title} aside={newConversationButton}>
      {isLoading && <p className={styles.loading}>{labels.loading}</p>}
      {!isLoading && (
        <MessageList
          messages={state.messages}
          pendingText={state.pendingText}
          isPendingSpoken={state.isPendingSpoken}
          draftAnswer={state.draftAnswer}
          isAnswering={isAnswering}
        />
      )}
      {state.noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(labels.notices, state.noticeCode, labels.notices.fallback)}
        </p>
      )}
      <ChatComposer isBusy={isBusy} onSend={send} onStop={stop} />
    </Panel>
  );
}
