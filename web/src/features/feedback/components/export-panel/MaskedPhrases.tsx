/**
 * @file MaskedPhrases.tsx
 * @description 학습 데이터 창의 내보내기 탭 — 묶음에서 가릴 문구를 더하고 지웁니다(TR-12).
 * @module features/feedback/components/export-panel/MaskedPhrases
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { canAddPhrase } from "@/features/feedback/lib/exportView";
import { MAX_PHRASE_LENGTH } from "@/features/feedback/types/export";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ExportPanel.module.css";

type MaskedPhrasesProps = {
  /** 등록한 문구(등록한 순서) */
  phrases: readonly string[];
  /** 문구를 더합니다. 더했으면 true */
  onAdd: (phrase: string) => Promise<boolean>;
  onRemove: (phrase: string) => Promise<void>;
};

/**
 * 가릴 문구를 적는 칸과 등록한 문구의 목록을 그립니다.
 * @param {MaskedPhrasesProps} props - 문구와 더하고 지우는 동작
 * @returns {ReactNode} 칸과 목록
 */
export function MaskedPhrases({ phrases, onAdd, onRemove }: MaskedPhrasesProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.data.export.phrases;
  const inputId = useId();
  const [draft, setDraft] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const canAdd = canAddPhrase(phrases, draft) && !isSaving;

  /** 적은 문구를 더하고, 더했으면 칸을 비웁니다. */
  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canAdd) {
      return;
    }
    setIsSaving(true);
    const isAdded = await onAdd(draft);
    setIsSaving(false);
    if (isAdded) {
      setDraft("");
    }
  };

  return (
    <div className={styles.section}>
      <label className={styles.heading} htmlFor={inputId}>
        {labels.title}
      </label>
      <p className={styles.note}>{labels.note}</p>
      <form className={styles.phraseForm} onSubmit={(event) => void handleSubmit(event)}>
        <input
          id={inputId}
          type="text"
          className={styles.input}
          value={draft}
          maxLength={MAX_PHRASE_LENGTH}
          placeholder={labels.placeholder}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button type="submit" className={styles.button} disabled={!canAdd}>
          {labels.add}
        </button>
      </form>
      {phrases.length > 0 && (
        <ul className={styles.phraseList} aria-label={labels.listLabel}>
          {phrases.map((phrase) => (
            <li key={phrase} className={styles.phrase}>
              <span className={styles.phraseText}>{phrase}</span>
              <button
                type="button"
                className={styles.removeButton}
                aria-label={t("feedback.data.export.phrases.remove", { phrase })}
                onClick={() => void onRemove(phrase)}
              >
                <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                  <path d="M1 1l8 8M9 1l-8 8" stroke="currentColor" strokeWidth="1.4" fill="none" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
