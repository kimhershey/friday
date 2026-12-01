/**
 * @file MemoryEditor.tsx
 * @description 기억 창(FW-02)에서 기억 한 건의 글을 적거나 고치는 칸입니다.
 * @module features/memory/components/memory-editor/MemoryEditor
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { MAX_MEMORY_CHARACTERS } from "@/features/memory/types/memory";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MemoryEditor.module.css";

type MemoryEditorProps = {
  /** 칸의 이름(새 기억, 기억 고치기) */
  label: string;
  /** 처음 채워 둘 글 */
  initialText?: string;
  /** 저장합니다. 저장했으면 true를 돌려주고, 그러면 칸을 닫습니다. */
  onSave: (text: string) => Promise<boolean>;
  onClose: () => void;
};

/**
 * 기억의 글을 적는 칸과 저장, 취소 단추를 그립니다.
 * @param {MemoryEditorProps} props - 칸의 이름, 처음 글, 저장과 닫기
 * @returns {ReactNode} 입력 칸
 */
export function MemoryEditor({ label, initialText = "", onSave, onClose }: MemoryEditorProps): ReactNode {
  const { strings, t } = useLocale();
  const [text, setText] = useState(initialText);
  const [isSaving, setIsSaving] = useState(false);
  const inputId = useId();
  const labels = strings.memory.editor;
  const trimmed = text.trim();
  const canSave = trimmed !== "" && trimmed !== initialText && !isSaving;

  /** 저장하고, 저장했으면 칸을 닫습니다. 실패하면 적은 글을 그대로 둡니다. */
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

  return (
    <form className={styles.form} onSubmit={(event) => void handleSubmit(event)}>
      <label htmlFor={inputId} className={styles.label}>
        {label}
      </label>
      <input
        id={inputId}
        type="text"
        className={styles.input}
        value={text}
        maxLength={MAX_MEMORY_CHARACTERS}
        placeholder={labels.placeholder}
        autoComplete="off"
        autoFocus
        onChange={(event) => setText(event.target.value)}
      />
      <div className={styles.actions}>
        <span className={styles.count}>
          {t("memory.editor.limit", { count: text.length, max: MAX_MEMORY_CHARACTERS })}
        </span>
        <button type="submit" className={styles.primaryButton} disabled={!canSave}>
          {labels.save}
        </button>
        <button type="button" className={styles.button} onClick={onClose}>
          {labels.cancel}
        </button>
      </div>
    </form>
  );
}
