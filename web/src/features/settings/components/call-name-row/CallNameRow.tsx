/**
 * @file CallNameRow.tsx
 * @description 프라이데이가 사용자를 부르는 이름을 적는 줄 — 설정 창의 시스템 탭과 첫 설정 화면이 함께 씁니다.
 * @module features/settings/components/call-name-row/CallNameRow
 *
 * 비워 두고 저장하면 프라이데이는 이름 없이 말합니다("생일을 3월 15일로 기억하겠습니다").
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import type { UserProfileView } from "@/features/settings/hooks/useUserProfile";
import { trimCallName } from "@/features/settings/lib/userProfile";
import { CALL_NAME_MAX_LENGTH } from "@/features/settings/types/userProfile";
import { useLocale } from "@/i18n/useLocale";

import styles from "./CallNameRow.module.css";

type CallNameRowProps = {
  /** 부르는 이름과 저장하는 동작 */
  view: UserProfileView;
};

/**
 * 부르는 이름을 적는 칸과 저장 단추를 그립니다. 값을 받기 전에는 오류 안내만 그립니다.
 * @param {CallNameRowProps} props - 부르는 이름과 저장하는 동작
 * @returns {ReactNode} 이름 줄과 안내
 */
export function CallNameRow({ view }: CallNameRowProps): ReactNode {
  const { strings } = useLocale();
  // 칸에 적는 중인 글. 손대지 않았으면 null이고 저장된 이름을 보입니다.
  const [draft, setDraft] = useState<string | null>(null);
  const inputId = useId();
  const hintId = useId();
  const labels = strings.settings.system.callName;
  const { callName, isSaving } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );
  if (callName === null) {
    return notice;
  }

  const text = draft ?? callName;
  const trimmed = trimCallName(text);
  const isChanged = trimmed !== callName;
  const canSave = isChanged && !isSaving;

  /** 적은 이름을 저장합니다. 저장했으면 칸은 저장된 이름을 다시 보입니다. */
  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canSave) {
      return;
    }
    const isSaved = await view.save(trimmed);
    if (isSaved) {
      setDraft(null);
    }
  };

  return (
    <form className={styles.block} onSubmit={(event) => void handleSubmit(event)}>
      <div className={styles.row}>
        <label htmlFor={inputId} className={styles.label}>
          {labels.label}
          <span id={hintId} className={styles.hint}>
            {labels.hint}
          </span>
        </label>
        <input
          id={inputId}
          type="text"
          className={styles.input}
          value={text}
          maxLength={CALL_NAME_MAX_LENGTH}
          placeholder={labels.placeholder}
          autoComplete="off"
          aria-describedby={hintId}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button type="submit" className={styles.action} disabled={!canSave}>
          {labels.save}
        </button>
      </div>
      {notice}
    </form>
  );
}
