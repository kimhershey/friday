/**
 * @file MemoryLimit.tsx
 * @description 기억 창(FW-02)의 최대 건수 줄 — 넣을 수 있는 기억의 최대 건수를 바꿉니다. 지금 건수보다 낮추면 지워질 건수를 알리고 한 번 더 확인합니다.
 * @module features/memory/components/memory-limit/MemoryLimit
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { countOverLimit, formatCount, parseLimitInput } from "@/features/memory/lib/memoryView";
import { MEMORY_LIMIT_MAX, MEMORY_LIMIT_MIN } from "@/features/memory/types/memory";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MemoryLimit.module.css";

/** 최대 건수 칸에 적을 수 있는 글자 수. */
const INPUT_MAX_LENGTH = String(MEMORY_LIMIT_MAX).length;

export type MemoryLimitState = {
  /** 지금의 최대 건수 */
  maxCount: number;
  /** 지금 저장된 건수 */
  total: number;
};

type MemoryLimitProps = {
  limit: MemoryLimitState;
  /** 최대 건수를 저장합니다. 저장했으면 true */
  onSave: (maxCount: number) => Promise<boolean>;
};

/**
 * 기억 최대 건수를 적는 칸과 저장 단추를 그립니다.
 * @param {MemoryLimitProps} props - 지금의 최대 건수와 저장된 건수, 저장하는 동작
 * @returns {ReactNode} 최대 건수 줄과 안내
 */
export function MemoryLimit({ limit, onSave }: MemoryLimitProps): ReactNode {
  const { strings, t, locale } = useLocale();
  // 칸에 적는 중인 글. 손대지 않았으면 null이고 저장된 값을 보입니다.
  const [draft, setDraft] = useState<string | null>(null);
  const [isConfirming, setIsConfirming] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const inputId = useId();
  const hintId = useId();
  const labels = strings.memory.limit;

  const text = draft ?? String(limit.maxCount);
  const parsed = parseLimitInput(text);
  const isInvalid = draft !== null && parsed === null;
  const isChanged = parsed !== null && parsed !== limit.maxCount;
  const canSave = isChanged && !isSaving;
  const overCount = parsed === null ? 0 : countOverLimit(limit.total, parsed);

  /** 칸의 글을 바꾸면 확인을 기다리던 상태를 풉니다. */
  const handleChange = (value: string): void => {
    setDraft(value);
    setIsConfirming(false);
  };

  /** 적은 값을 버리고 저장된 값으로 돌아갑니다. */
  const handleKeep = (): void => {
    setDraft(null);
    setIsConfirming(false);
  };

  /** 저장합니다. 기억이 지워지는 값이면 먼저 한 번 더 묻습니다. */
  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canSave || parsed === null) {
      return;
    }
    // 지금 건수보다 낮추면 기억이 지워지므로 확인을 받습니다.
    if (overCount > 0 && !isConfirming) {
      setIsConfirming(true);
      return;
    }
    setIsSaving(true);
    const isSaved = await onSave(parsed);
    setIsSaving(false);
    setIsConfirming(false);
    if (isSaved) {
      setDraft(null);
    }
  };

  const rangeHint = t("memory.limit.range", {
    min: formatCount(MEMORY_LIMIT_MIN, locale),
    max: formatCount(MEMORY_LIMIT_MAX, locale),
  });

  return (
    <form className={styles.limit} onSubmit={(event) => void handleSubmit(event)}>
      <div className={styles.row}>
        <label htmlFor={inputId} className={styles.label}>
          {labels.label}
        </label>
        <input
          id={inputId}
          type="text"
          inputMode="numeric"
          className={styles.input}
          value={text}
          maxLength={INPUT_MAX_LENGTH}
          autoComplete="off"
          aria-invalid={isInvalid}
          aria-describedby={hintId}
          onChange={(event) => handleChange(event.target.value)}
        />
        <span className={styles.unit}>{labels.unit}</span>
        {!isConfirming && (
          <button type="submit" className={styles.button} disabled={!canSave}>
            {labels.save}
          </button>
        )}
      </div>

      {isConfirming && (
        <div className={styles.confirm} role="alert">
          <p className={styles.confirmText}>
            {t("memory.limit.confirm", {
              total: formatCount(limit.total, locale),
              count: formatCount(overCount, locale),
            })}
          </p>
          <div className={styles.actions}>
            <button type="submit" className={styles.dangerButton} disabled={isSaving}>
              {labels.confirmSave}
            </button>
            <button type="button" className={styles.quietButton} onClick={handleKeep}>
              {labels.keep}
            </button>
          </div>
        </div>
      )}

      <p id={hintId} className={isInvalid ? `${styles.hint} ${styles.hintInvalid}` : styles.hint}>
        {isInvalid ? rangeHint : labels.note}
      </p>
    </form>
  );
}
