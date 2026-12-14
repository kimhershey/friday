/**
 * @file CopyButton.tsx
 * @description 대화 판의 답을 클립보드에 넣는 단추 — 누르면 잠깐 넣었는지 알립니다.
 * @module features/chat/components/copy-button/CopyButton
 */

"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/common/components/icon/Icon";
import { copyText } from "@/features/chat/services/clipboardClient";
import { useLocale } from "@/i18n/useLocale";

import styles from "./CopyButton.module.css";

/** 넣었는지 알리는 글을 보이는 시간(ms). */
const RESULT_MS = 2000;

type CopyState = "idle" | "copied" | "failed";

type CopyButtonProps = {
  /** 클립보드에 넣을 글 */
  text: string;
};

/**
 * 복사 단추를 그립니다.
 * @param {CopyButtonProps} props - 넣을 글
 * @returns {ReactNode} 복사 단추
 */
export function CopyButton({ text }: CopyButtonProps): ReactNode {
  const { strings } = useLocale();
  const [state, setState] = useState<CopyState>("idle");
  const timerRef = useRef<number | null>(null);

  // 단추가 사라지면 되돌리려던 타이머를 치웁니다.
  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleClick = async (): Promise<void> => {
    const wasCopied = await copyText(text);
    setState(wasCopied ? "copied" : "failed");
    // 잠깐 뒤에 처음 글로 되돌립니다.
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
    }
    timerRef.current = window.setTimeout(() => setState("idle"), RESULT_MS);
  };

  return (
    <button
      type="button"
      className={styles.button}
      title={strings.chat.copy.idle}
      onClick={() => void handleClick()}
    >
      <Icon name={state === "copied" ? "check" : "copy"} size={14} />
      {/* 평소에는 아이콘만 보이고 글은 화면 읽기 프로그램에만 들립니다. 복사한 뒤에는 결과를 글로도 보입니다. */}
      <span aria-live="polite" className={state === "idle" ? styles.visuallyHidden : undefined}>
        {strings.chat.copy[state]}
      </span>
    </button>
  );
}
