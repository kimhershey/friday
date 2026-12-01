/**
 * @file ChatComposer.tsx
 * @description 대화 판의 입력 줄 — 글을 적어 보내고, 답을 받는 중에는 정지할 수 있습니다.
 * @module features/chat/components/chat-composer/ChatComposer
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { useLocale } from "@/i18n/useLocale";

import styles from "./ChatComposer.module.css";

/** 백엔드가 받는 가장 긴 말(backend/app/schemas/conversations.py와 같습니다). */
const MAX_INPUT_CHARACTERS = 20000;

type ChatComposerProps = {
  /** 답을 기다리거나 받는 중인지 */
  isBusy: boolean;
  /** 글을 보냅니다. 보냈으면 true */
  onSend: (text: string) => Promise<boolean>;
  /** 답을 멈춥니다. */
  onStop: () => void;
};

/**
 * 입력란, 보내기 단추, 정지 단추를 그립니다.
 * @param {ChatComposerProps} props - 바쁜지, 보내기, 정지
 * @returns {ReactNode} 입력 줄
 */
export function ChatComposer({ isBusy, onSend, onStop }: ChatComposerProps): ReactNode {
  const { strings } = useLocale();
  const inputId = useId();
  const [text, setText] = useState("");
  const labels = strings.chat;
  const canSend = !isBusy && text.trim() !== "";

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canSend) {
      return;
    }
    // 보내는 동안 입력란을 비우고, 보내지 못했으면 적었던 글을 되돌려 놓습니다.
    const sentText = text;
    setText("");
    const wasSent = await onSend(sentText);
    if (!wasSent) {
      setText((current) => (current === "" ? sentText : current));
    }
  };

  return (
    <form className={styles.composer} onSubmit={(event) => void handleSubmit(event)}>
      <label className={styles.visuallyHidden} htmlFor={inputId}>
        {labels.inputLabel}
      </label>
      <input
        id={inputId}
        className={styles.input}
        type="text"
        autoComplete="off"
        maxLength={MAX_INPUT_CHARACTERS}
        placeholder={labels.inputPlaceholder}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <button
        type="submit"
        className={styles.sendButton}
        aria-label={labels.send}
        disabled={!canSend}
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M5 12h14" />
          <path d="M13 6l6 6-6 6" />
        </svg>
      </button>
      <button type="button" className={styles.stopButton} disabled={!isBusy} onClick={onStop}>
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <rect x="6" y="6" width="12" height="12" rx="1.5" />
        </svg>
        <span>{labels.stop}</span>
      </button>
    </form>
  );
}
