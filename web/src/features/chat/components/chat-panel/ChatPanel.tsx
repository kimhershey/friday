/**
 * @file ChatPanel.tsx
 * @description 주 화면(HD-03)의 대화 판 — 글로 묻고 답을 생성되는 대로 봅니다.
 * @module features/chat/components/chat-panel/ChatPanel
 *
 * 말로 주고받은 대화도 같은 목록에 바로 나타납니다(UI-01, VO-10). 머리 줄의 "넓혀 보기"로 판을 키웁니다.
 */

"use client";

import type { ReactNode } from "react";

import { Icon } from "@/common/components/icon/Icon";
import { Panel } from "@/common/components/panel/Panel";
import { pickLabel } from "@/common/lib/pickLabel";
import { ChatComposer } from "@/features/chat/components/chat-composer/ChatComposer";
import { MessageList } from "@/features/chat/components/message-list/MessageList";
import { useChatRequest } from "@/features/chat/hooks/useChatRequest";
import { useConversation } from "@/features/chat/hooks/useConversation";
import type {
  ChatExpansion,
  ChatMessage,
  ChatRequest,
  SpokenTurn,
} from "@/features/chat/types/chat";
import { AnswerFeedback } from "@/features/feedback/components/answer-feedback/AnswerFeedback";
import { RecordingToggle } from "@/features/feedback/components/recording-toggle/RecordingToggle";
import { useAnswerFeedback } from "@/features/feedback/hooks/useAnswerFeedback";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ChatPanel.module.css";

const TITLE_ID = "hud-chat-panel-title";

type ChatPanelProps = {
  /** 말로 시작한 턴의 지금 모습. 없으면 null */
  spokenTurn: SpokenTurn | null;
  /** 프라이데이의 말하기와 답 만들기를 멈춥니다. */
  onStopSpoken: () => void;
  /** 화면의 다른 곳이 대신 적어 달라고 한 말. 없으면 null */
  request?: ChatRequest | null;
  /** 그 말을 보내기 시작했을 때. 주 화면이 요청을 치웁니다. */
  onRequestTaken?: () => void;
  /** 넓혀 보는지와 그것을 바꾸는 동작. 없으면 넓혀 보기 단추를 그리지 않습니다. */
  expansion?: ChatExpansion;
  /** 입력 칸 바로 위에 그릴 것(글로 시킨 일의 승인 카드). 없으면 그리지 않습니다. */
  aboveComposer?: ReactNode;
};

/**
 * 대화 판을 그립니다.
 * @param {ChatPanelProps} props - 말로 시작한 턴과 그것을 멈추는 함수, 대신 적어 달라고 한 말, 넓혀 보기, 입력 칸 위에 그릴 것
 * @returns {ReactNode} 대화 판
 */
export function ChatPanel({
  spokenTurn,
  onStopSpoken,
  request = null,
  onRequestTaken,
  expansion,
  aboveComposer = null,
}: ChatPanelProps): ReactNode {
  const { strings } = useLocale();
  const { state, isBusy, send, stop, startNew } = useConversation({
    turn: spokenTurn,
    stop: onStopSpoken,
  });
  // 작업 창의 실행 단추처럼 다른 곳에서 시킨 말은 사용자가 적은 것처럼 보냅니다.
  useChatRequest({ request, isBusy, send, onTaken: onRequestTaken });
  // 턴이 끝나 메시지가 늘면 평가를 다시 가져와, 말로 남긴 평가도 보이게 합니다.
  const feedback = useAnswerFeedback(state.conversationId, state.messages.length);
  const labels = strings.chat;
  const isLoading = state.phase === "loading";
  const isAnswering = state.phase === "sending" || state.phase === "streaming";
  const canStartNew = !isBusy && state.messages.length > 0;

  /** 저장된 답 아래에 평가 줄을 붙입니다. 피드백을 모으지 않을 때는 붙이지 않습니다. */
  const renderAnswerFeedback = (message: ChatMessage): ReactNode => {
    const takesFeedback = feedback.isCollecting && feedback.isRecorded;
    if (!takesFeedback) {
      return null;
    }
    return (
      <AnswerFeedback
        answer={{ messageId: message.id, text: message.text }}
        feedback={feedback.feedbackOf(message.id)}
        actions={feedback.actions}
      />
    );
  };

  // 기록하지 않는 대화로 정하는 단추는 피드백을 모으는 중이고 대화가 있을 때만 보입니다.
  const showsRecordingToggle = feedback.isCollecting && state.conversationId !== null;
  const expansionLabel = expansion?.isExpanded === true ? labels.shrink : labels.expand;
  const headerActions = (
    <>
      {showsRecordingToggle && (
        <RecordingToggle isRecorded={feedback.isRecorded} onChange={feedback.setRecorded} />
      )}
      {expansion !== undefined && (
        <button
          type="button"
          className={styles.iconButton}
          aria-pressed={expansion.isExpanded}
          aria-label={expansionLabel}
          title={expansionLabel}
          onClick={expansion.onToggle}
        >
          <Icon name={expansion.isExpanded ? "shrink" : "expand"} size={15} />
        </button>
      )}
      <button
        type="button"
        className={styles.iconButton}
        aria-label={labels.newConversation}
        title={labels.newConversation}
        disabled={!canStartNew}
        onClick={startNew}
      >
        <Icon name="plus" size={16} />
      </button>
    </>
  );
  const showsUnrecordedNote = showsRecordingToggle && !feedback.isRecorded;

  return (
    <Panel titleId={TITLE_ID} title={labels.title} icon="chat" aside={headerActions}>
      {showsUnrecordedNote && (
        <p className={styles.unrecorded}>{strings.feedback.recording.note}</p>
      )}
      {isLoading && <p className={styles.loading}>{labels.loading}</p>}
      {!isLoading && (
        <MessageList
          messages={state.messages}
          pendingText={state.pendingText}
          isPendingSpoken={state.isPendingSpoken}
          draftAnswer={state.draftAnswer}
          isAnswering={isAnswering}
          renderAnswerExtras={renderAnswerFeedback}
        />
      )}
      {state.noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(labels.notices, state.noticeCode, labels.notices.fallback)}
        </p>
      )}
      {feedback.noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(
            strings.feedback.notices,
            feedback.noticeCode,
            strings.feedback.notices.fallback,
          )}
        </p>
      )}
      {aboveComposer}
      <ChatComposer isBusy={isBusy} onSend={send} onStop={stop} />
    </Panel>
  );
}
