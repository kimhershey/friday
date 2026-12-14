/**
 * @file MemoryLimitRow.tsx
 * @description 설정 창의 시스템 탭 — 넣을 수 있는 기억의 최대 개수를 바꾸는 줄입니다. 지금 건수보다 낮추면 지워질 건수를 알리고 한 번 더 확인합니다(CH-05).
 * @module features/settings/components/system-tab/MemoryLimitRow
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { countOverLimit, formatCount, parseLimitInput } from "@/features/memory/lib/memoryView";
import { MEMORY_LIMIT_MAX, MEMORY_LIMIT_MIN } from "@/features/memory/types/memory";
import type { MemoryLimitView } from "@/features/settings/hooks/useMemoryLimit";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MemoryLimitRow.module.css";

/** 최대 개수 칸에 적을 수 있는 글자 수. */
const INPUT_MAX_LENGTH = String(MEMORY_LIMIT_MAX).length;

type MemoryLimitRowProps = {
  /** 최대 개수, 저장된 건수와 저장하는 동작 */
  view: MemoryLimitView;
};

/**
 * 기억 최대 개수를 적는 칸과 저장 단추를 그립니다. 값을 받기 전에는 오류 안내만 그립니다.
 * @param {MemoryLimitRowProps} props - 최대 개수, 저장된 건수, 저장하는 동작
 * @returns {ReactNode} 최대 개수 줄과 안내
 */
export function MemoryLimitRow({ view }: MemoryLimitRowProps): ReactNode {
  const { strings, t, locale } = useLocale();
  // 칸에 적는 중인 글. 손대지 않았으면 null이고 저장된 값을 보입니다.
  const [draft, setDraft] = useState<string | null>(null);
  const [isConfirming, setIsConfirming] = useState(false);
  const inputId = useId();
  const hintId = useId();
  const labels = strings.settings.system.memoryLimit;
  const { maxCount, total, isSaving } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );
  if (maxCount === null) {
    return notice;
  }

  const text = draft ?? String(maxCount);
  const parsed = parseLimitInput(text);
  const isInvalid = draft !== null && parsed === null;
  const isChanged = parsed !== null && parsed !== maxCount;
  const canSave = isChanged && !isSaving;
  const overCount = parsed === null || total === null ? 0 : countOverLimit(total, parsed);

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
    const isSaved = await view.save(parsed);
    setIsConfirming(false);
    if (isSaved) {
      setDraft(null);
    }
  };

  let hint = labels.hintUnknown;
  if (total !== null) {
    hint = t("settings.system.memoryLimit.hint", { total: formatCount(total, locale) });
  }

  return (
    <form className={styles.limit} onSubmit={(event) => void handleSubmit(event)}>
      <div className={styles.row}>
        <label htmlFor={inputId} className={styles.label}>
          {labels.label}
          <span id={hintId} className={styles.hint}>
            {hint}
          </span>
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
          <button type="submit" className={styles.action} disabled={!canSave}>
            {labels.save}
          </button>
        )}
      </div>

      {isInvalid && (
        <p className={styles.problem} role="alert">
          {t("settings.system.memoryLimit.range", {
            min: formatCount(MEMORY_LIMIT_MIN, locale),
            max: formatCount(MEMORY_LIMIT_MAX, locale),
          })}
        </p>
      )}

      {isConfirming && total !== null && (
        <div className={styles.confirm} role="alert">
          <p className={styles.confirmText}>
            {t("settings.system.memoryLimit.confirm", {
              total: formatCount(total, locale),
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
      {notice}
    </form>
  );
}
