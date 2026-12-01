/**
 * @file ChatPanel.tsx
 * @description 주 화면(HD-03)의 대화 판 — 글로 묻고 답을 생성되는 대로 봅니다.
 * @module features/chat/components/chat-panel/ChatPanel
 *
 * 음성으로 주고받은 말은 음성 단계에서 같은 목록에 함께 남습니다.
 */

"use client";

import type { ReactNode } from "react";

import { Panel } from "@/common/components/panel/Panel";
import { pickLabel } from "@/common/lib/pickLabel";
import { ChatComposer } from "@/features/chat/components/chat-composer/ChatComposer";
import { MessageList } from "@/features/chat/components/message-list/MessageList";
import { useConversation } from "@/features/chat/hooks/useConversation";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ChatPanel.module.css";

const TITLE_ID = "hud-chat-panel-title";

/**
 * 대화 판을 그립니다.
 * @returns {ReactNode} 대화 판
 */
export function ChatPanel(): ReactNode {
  const { strings } = useLocale();
  const { state, isBusy, send, stop, startNew } = useConversation();
  const labels = strings.chat;
  const isLoading = state.phase === "loading";
  const isAnswering = state.phase === "sending" || state.phase === "streaming";
  const canStartNew = state.phase === "idle" && state.messages.length > 0;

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
