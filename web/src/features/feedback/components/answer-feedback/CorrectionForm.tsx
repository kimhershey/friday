/**
 * @file CorrectionForm.tsx
 * @description 답을 고쳐 쓰는 칸 — 고친 글을 적어 저장하거나, 앞서 남긴 고친 답을 지웁니다(TR-09).
 * @module features/feedback/components/answer-feedback/CorrectionForm
 */

"use client";

import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";

import { MAX_CORRECTION_LENGTH } from "@/features/feedback/types/feedback";
import { useLocale } from "@/i18n/useLocale";

import styles from "./AnswerFeedback.module.css";

type CorrectionFormProps = {
  /** 칸에 처음 채울 글: 앞서 고친 답, 없으면 원래의 답 */
  initialText: string;
  /** 앞서 남긴 고친 답이 있는지. 있으면 지우는 단추를 보입니다. */
  hasCorrection: boolean;
  /** 고친 글을 저장합니다. 저장했으면 true */
  onSave: (text: string) => Promise<boolean>;
  /** 앞서 남긴 고친 답을 지웁니다. */
  onRemove: () => Promise<void>;
  /** 칸을 닫습니다. */
  onClose: () => void;
};

/**
 * 답을 고쳐 쓰는 칸을 그립니다.
 * @param {CorrectionFormProps} props - 처음 글, 저장, 지우기, 닫기
 * @returns {ReactNode} 고쳐 쓰는 칸
 */
export function CorrectionForm({
  initialText,
  hasCorrection,
  onSave,
  onRemove,
  onClose,
}: CorrectionFormProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.answer.form;
  const inputId = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [text, setText] = useState(initialText);
  const [isSaving, setIsSaving] = useState(false);

  // 목록의 아래쪽에서 열려도 칸이 보이게 합니다.
  useEffect(() => {
    formRef.current?.scrollIntoView({ block: "nearest" });
  }, []);

  const trimmed = text.trim();
  const canSave = trimmed !== "" && !isSaving;

  /** 고친 글을 저장하고, 저장했으면 칸을 닫습니다. */
  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canSave) {
      return;
    }
    setIsSaving(true);
    const isSaved = await onSave(trimmed);
    setIsSaving(false);
    if (isSaved) {
      onClose();
    }
  };

  /** 앞서 남긴 고친 답을 지우고 칸을 닫습니다. */
  const handleRemove = async (): Promise<void> => {
    await onRemove();
    onClose();
  };

  return (
    <form ref={formRef} className={styles.form} onSubmit={(event) => void handleSubmit(event)}>
      <label className={styles.formLabel} htmlFor={inputId}>
        {labels.label}
      </label>
      <textarea
        id={inputId}
        className={styles.input}
        value={text}
        maxLength={MAX_CORRECTION_LENGTH}
        rows={4}
        onChange={(event) => setText(event.target.value)}
      />
      <div className={styles.formActions}>
        <span className={styles.count}>
          {t("feedback.answer.form.count", { count: text.length, max: MAX_CORRECTION_LENGTH })}
        </span>
        {hasCorrection && (
          <button type="button" className={styles.textButton} onClick={() => void handleRemove()}>
            {labels.remove}
          </button>
        )}
        <button type="button" className={styles.textButton} onClick={onClose}>
          {labels.cancel}
        </button>
        <button type="submit" className={styles.primaryButton} disabled={!canSave}>
          {labels.save}
        </button>
      </div>
    </form>
  );
}
