/**
 * @file YieldPrograms.tsx
 * @description 설정 창의 운영 모드 탭 — GPU를 양보할 프로그램을 보이고, 더하고 뺍니다(시안 WSettings, NF-03).
 * @module features/settings/components/operating-tab/YieldPrograms
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { findProgramProblem, unlistedCandidates } from "@/features/settings/lib/yieldSettings";
import type { ProgramDraftProblem, YieldSettings } from "@/features/settings/types/yieldSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./OperatingTab.module.css";

type YieldProgramsProps = {
  /** 지금의 양보하는 규칙 */
  settings: YieldSettings;
  /** 지금 켜져 있어 고를 만한 프로그램 */
  candidates: string[];
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 프로그램을 더합니다. 더해졌으면 true */
  onAdd: (program: string) => Promise<boolean>;
  /** 프로그램을 뺍니다. */
  onRemove: (program: string) => void;
};

/**
 * 양보할 프로그램의 목록과 더하는 칸을 그립니다.
 * @param {YieldProgramsProps} props - 규칙, 고를 만한 프로그램, 상태, 더하고 빼는 함수
 * @returns {ReactNode} 설명, 프로그램 목록, 더하는 칸
 */
export function YieldPrograms({
  settings,
  candidates,
  isSaving,
  onAdd,
  onRemove,
}: YieldProgramsProps): ReactNode {
  const { strings, t } = useLocale();
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<ProgramDraftProblem | null>(null);
  const inputId = useId();
  const listId = useId();
  const labels = strings.settings.operating.programs;
  const suggestions = unlistedCandidates(candidates, settings);

  /** 고쳐 적기 시작하면 지난 알림을 지웁니다. */
  const changeDraft = (text: string): void => {
    setDraft(text);
    setProblem(null);
  };
  /** 적은 이름을 확인하고 더합니다. 더해지면 칸을 비웁니다. */
  const add = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const found = findProgramProblem(draft, settings);
    setProblem(found);
    if (found !== null) {
      return;
    }
    const isAdded = await onAdd(draft);
    if (isAdded) {
      setDraft("");
    }
  };

  return (
    <section className={styles.programs} aria-label={labels.title}>
      <p className={styles.programsTitle}>{labels.title}</p>
      <p className={styles.hint}>{labels.hint}</p>

      {settings.programs.length === 0 && <p className={styles.hint}>{labels.empty}</p>}
      {settings.programs.length > 0 && (
        <ul className={styles.programList}>
          {settings.programs.map((program) => (
            <li key={program} className={styles.program}>
              <span className={styles.programName}>{program}</span>
              <button
                type="button"
                className={styles.button}
                disabled={isSaving}
                aria-label={t("settings.operating.programs.removeLabel", { program })}
                onClick={() => onRemove(program)}
              >
                {labels.remove}
              </button>
            </li>
          ))}
        </ul>
      )}

      <form className={styles.addForm} onSubmit={(event) => void add(event)} noValidate>
        <label className={styles.addLabel} htmlFor={inputId}>
          {labels.inputLabel}
        </label>
        <div className={styles.addLine}>
          <input
            id={inputId}
            type="text"
            className={styles.input}
            value={draft}
            list={listId}
            placeholder={labels.placeholder}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={problem !== null}
            onChange={(event) => changeDraft(event.target.value)}
          />
          <button type="submit" className={styles.button} disabled={isSaving}>
            {labels.add}
          </button>
        </div>
        {/* 지금 켜져 있는 프로그램을 고를 수 있게 내놓습니다. 알 수 없으면 비어 있습니다. */}
        <datalist id={listId}>
          {suggestions.map((candidate) => (
            <option key={candidate} value={candidate} />
          ))}
        </datalist>
        {problem !== null && (
          <p className={styles.problem} role="alert">
            {t(`settings.operating.programs.problems.${problem}`, { max: settings.maxPrograms })}
          </p>
        )}
      </form>
    </section>
  );
}
