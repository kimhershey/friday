/**
 * @file ChatComposer.tsx
 * @description 대화 판의 입력 줄 — 글을 적어 보내고, 답을 받는 중에는 정지할 수 있습니다.
 * @module features/chat/components/chat-composer/ChatComposer
 *
 * 입력란은 여러 줄입니다. Enter로 보내고 Shift+Enter로 줄을 바꿉니다. 한글을 조합하는 중의 Enter는
 * 글자를 끝맺는 데 쓰이므로 보내지 않습니다.
 */

"use client";

import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { useLocale } from "@/i18n/useLocale";

import styles from "./ChatComposer.module.css";

/** 백엔드가 받는 가장 긴 말(backend/app/schemas/conversations.py와 같습니다). */
const MAX_INPUT_CHARACTERS = 20000;

/** 입력란이 글에 맞춰 늘어나는 가장 큰 높이(px). 넘으면 입력란 안에서 굴립니다. */
const MAX_INPUT_HEIGHT = 132;

/** 한글 같은 조합 입력이 진행 중일 때 브라우저가 알리는 키 번호. */
const COMPOSING_KEY_CODE = 229;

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
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const labels = strings.chat;
  const canSend = !isBusy && text.trim() !== "";

  // 입력란의 높이를 적은 글에 맞춥니다. 한 줄일 때는 스타일의 처음 높이(44px)입니다.
  useLayoutEffect(() => {
    const input = inputRef.current;
    if (input === null) {
      return;
    }
    input.style.height = "auto";
    // scrollHeight에는 테두리가 들어 있지 않으므로 더합니다.
    const borderHeight = input.offsetHeight - input.clientHeight;
    input.style.height = `${Math.min(input.scrollHeight + borderHeight, MAX_INPUT_HEIGHT)}px`;
  }, [text]);

  /** 적은 글을 보냅니다. */
  const submit = async (): Promise<void> => {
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

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    void submit();
  };

  /** Enter로 보냅니다. Shift+Enter는 줄바꿈으로 두고, 조합 중의 Enter는 건드리지 않습니다. */
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    const isComposing = event.nativeEvent.isComposing || event.keyCode === COMPOSING_KEY_CODE;
    const isPlainEnter = event.key === "Enter" && !event.shiftKey;
    if (!isPlainEnter || isComposing) {
      return;
    }
    event.preventDefault();
    void submit();
  };

  return (
    <form className={styles.composer} onSubmit={handleSubmit}>
      <label className={styles.visuallyHidden} htmlFor={inputId}>
        {labels.inputLabel}
      </label>
      <textarea
        ref={inputRef}
        id={inputId}
        className={styles.input}
        rows={1}
        autoComplete="off"
        maxLength={MAX_INPUT_CHARACTERS}
        placeholder={labels.inputPlaceholder}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={handleKeyDown}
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
