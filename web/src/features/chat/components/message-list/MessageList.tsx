/**
 * @file MessageList.tsx
 * @description 대화 판의 메시지 목록 — 사용자의 말은 왼쪽, 프라이데이의 답은 오른쪽에 놓습니다.
 * @module features/chat/components/message-list/MessageList
 */

"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { SourceList } from "@/features/chat/components/source-list/SourceList";
import { StopNotice } from "@/features/chat/components/stop-notice/StopNotice";
import { formatClock } from "@/features/chat/lib/chatView";
import type { ChatMessage, SourceLink } from "@/features/chat/types/chat";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MessageList.module.css";

type MessageListProps = {
  /** 저장된 메시지 */
  messages: readonly ChatMessage[];
  /** 보냈지만 아직 저장되지 않은 사용자의 말 */
  pendingText: string | null;
  /** 그 말이 말로 한 입력인지 */
  isPendingSpoken: boolean;
  /** 지금 받고 있는 답 */
  draftAnswer: string;
  /** 답을 기다리거나 받는 중인지 */
  isAnswering: boolean;
  /** 저장된 답 아래에 덧붙일 것(평가 단추 등)을 그립니다. 없으면 아무것도 붙이지 않습니다. */
  renderAnswerExtras?: (message: ChatMessage) => ReactNode;
};

type BubbleProps = {
  isUser: boolean;
  /** 말로 한 입력인지. 사용자의 말에만 씁니다. */
  isSpoken?: boolean;
  /** 말한 쪽과 시각을 적은 줄 */
  caption: string;
  text: string;
  /** 답을 만들 때 찾아본 웹 자료. 프라이데이의 답에만 씁니다. */
  sources?: readonly SourceLink[];
  /** 답 아래에 덧붙일 것. 프라이데이의 답에만 씁니다. */
  extras?: ReactNode;
};

/**
 * 글로 입력했다는 표시(자판 그림)를 그립니다.
 * @param {{ label: string }} props - 그림의 설명
 * @returns {ReactNode} 자판 그림
 */
function TypedIcon({ label }: { label: string }): ReactNode {
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      role="img"
      aria-label={label}
    >
      <rect x="3" y="7" width="18" height="11" rx="2" />
      <path d="M7 11h.01M11 11h.01M15 11h.01M8 14.5h8" />
    </svg>
  );
}

/**
 * 말로 입력했다는 표시(마이크 그림)를 그립니다.
 * @param {{ label: string }} props - 그림의 설명
 * @returns {ReactNode} 마이크 그림
 */
function SpokenIcon({ label }: { label: string }): ReactNode {
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      role="img"
      aria-label={label}
    >
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
    </svg>
  );
}

/**
 * 말 하나를 그립니다.
 * @param {BubbleProps} props - 말한 쪽, 입력 방법, 설명 줄, 글, 출처, 덧붙일 것
 * @returns {ReactNode} 말풍선
 */
function Bubble({
  isUser,
  isSpoken = false,
  caption,
  text,
  sources = [],
  extras = null,
}: BubbleProps): ReactNode {
  const { strings } = useLocale();

  if (isUser) {
    return (
      <li className={styles.userItem}>
        <div className={styles.userCaption}>
          {isSpoken && <SpokenIcon label={strings.chat.spokenInput} />}
          {!isSpoken && <TypedIcon label={strings.chat.typedInput} />}
          <span>{caption}</span>
        </div>
        <div className={styles.userText}>{text}</div>
      </li>
    );
  }
  return (
    <li className={styles.assistantItem}>
      <div className={styles.assistantCaption}>{caption}</div>
      <div className={styles.assistantText}>{text}</div>
      {sources.length > 0 && <SourceList sources={sources} />}
      {extras}
    </li>
  );
}

/**
 * 메시지 목록을 그리고, 새 글이 오면 맨 아래로 내립니다.
 * @param {MessageListProps} props - 저장된 메시지와 지금 주고받는 글
 * @returns {ReactNode} 메시지 목록
 */
export function MessageList({
  messages,
  pendingText,
  isPendingSpoken,
  draftAnswer,
  isAnswering,
  renderAnswerExtras,
}: MessageListProps): ReactNode {
  const { locale, strings, t } = useLocale();
  const listRef = useRef<HTMLUListElement>(null);
  const labels = strings.chat;

  // 새 글이 더해지면 맨 아래가 보이게 합니다.
  useEffect(() => {
    const list = listRef.current;
    if (list !== null) {
      list.scrollTop = list.scrollHeight;
    }
  }, [messages.length, pendingText, draftAnswer]);

  /** 저장된 메시지의 설명 줄을 만듭니다. */
  const captionOf = (message: ChatMessage): string => {
    const speaker = message.role === "user" ? labels.you : labels.assistant;
    const params = { speaker, time: formatClock(message.createdAt, locale) };
    if (message.interrupted) {
      return t("chat.captionInterrupted", params);
    }
    return t("chat.caption", params);
  };

  const hasNothing = messages.length === 0 && pendingText === null;
  if (hasNothing) {
    return <p className={styles.empty}>{labels.empty}</p>;
  }

  const answeringCaption = t("chat.captionAnswering", { speaker: labels.assistant });
  // 답의 첫 조각이 오기 전에는 설명 줄만 보여, 기다리는 중임을 알립니다.
  const draftText = draftAnswer === "" ? labels.waiting : draftAnswer;

  return (
    <ul ref={listRef} className={styles.list} aria-live="polite">
      {messages.map((message) => {
        // 턴을 멈춘 알림은 말풍선이 아니라 어디까지 했는지 적은 판으로 그립니다.
        if (message.stopReport !== null) {
          const time = formatClock(message.createdAt, locale);
          return <StopNotice key={message.id} report={message.stopReport} time={time} />;
        }
        const isUser = message.role === "user";
        const hasExtras = !isUser && renderAnswerExtras !== undefined;
        return (
          <Bubble
            key={message.id}
            isUser={isUser}
            isSpoken={message.isSpoken}
            caption={captionOf(message)}
            text={message.text}
            sources={message.sources}
            extras={hasExtras ? renderAnswerExtras(message) : null}
          />
        );
      })}
      {pendingText !== null && (
        <Bubble isUser isSpoken={isPendingSpoken} caption={labels.you} text={pendingText} />
      )}
      {isAnswering && <Bubble isUser={false} caption={answeringCaption} text={draftText} />}
    </ul>
  );
}
