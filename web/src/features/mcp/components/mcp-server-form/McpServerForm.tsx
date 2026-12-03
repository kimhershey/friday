/**
 * @file McpServerForm.tsx
 * @description MCP 서버를 더하는 칸 — 이름, 실행 명령, 환경변수의 이름을 적고, 실행할 명령을 줄이지 않고 보여 확인을 받습니다.
 * @module features/mcp/components/mcp-server-form/McpServerForm
 *
 * 등록하면 백엔드가 그 명령을 바로 실행하므로, 적는 단계와 확인하는 단계를 나눕니다.
 */

"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { findDraftProblems, splitEnvNames } from "@/features/mcp/lib/mcpView";
import type { McpDraftProblem, McpServerDraft } from "@/features/mcp/types/mcp";
import { useLocale } from "@/i18n/useLocale";

import styles from "./McpServerForm.module.css";

const EMPTY_DRAFT: McpServerDraft = { name: "", command: "", envNames: "", usesNetwork: false };

type McpServerFormProps = {
  /** 등록 요청의 답을 기다리는 중인지 */
  isBusy: boolean;
  /** 확인을 마친 값으로 서버를 등록합니다. 등록했으면 true */
  onSubmit: (draft: McpServerDraft) => Promise<boolean>;
  /** 더하기를 그만둡니다. */
  onCancel: () => void;
};

/**
 * 서버를 더하는 칸을 그립니다.
 * @param {McpServerFormProps} props - 잠금 여부, 등록과 취소
 * @returns {ReactNode} 적는 단계 또는 확인하는 단계
 */
export function McpServerForm({ isBusy, onSubmit, onCancel }: McpServerFormProps): ReactNode {
  const { strings, t } = useLocale();
  const [draft, setDraft] = useState<McpServerDraft>(EMPTY_DRAFT);
  const [problems, setProblems] = useState<McpDraftProblem[]>([]);
  const [isConfirming, setIsConfirming] = useState(false);
  const idPrefix = useId();
  const labels = strings.tools.mcp.form;

  /** 적은 값을 확인하고, 틀린 곳이 없으면 확인하는 단계로 넘어갑니다. */
  const goNext = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const found = findDraftProblems(draft);
    setProblems(found);
    setIsConfirming(found.length === 0);
  };

  /** 틀린 곳의 안내 글. 틀리지 않았으면 null */
  const problemText = (problem: McpDraftProblem): string | null =>
    problems.includes(problem) ? labels.problems[problem] : null;

  // 확인하는 단계: 실행할 명령을 줄이지 않고 보입니다.
  if (isConfirming) {
    const envNames = splitEnvNames(draft.envNames);
    let envText: string = labels.confirmNoEnv;
    if (envNames.length > 0) {
      envText = t("tools.mcp.form.confirmEnv", { names: envNames.join(", ") });
    }
    return (
      <div className={styles.form}>
        <h4 className={styles.heading}>{labels.confirmHeading}</h4>
        <p className={styles.command}>{draft.command.trim()}</p>
        <p className={styles.hint}>{envText}</p>
        <p className={styles.note}>{labels.confirmNote}</p>
        {isBusy && (
          <p className={styles.hint} role="status">
            {labels.submitting}
          </p>
        )}
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.primaryButton}
            disabled={isBusy}
            onClick={() => void onSubmit(draft)}
          >
            {labels.submit}
          </button>
          <button
            type="button"
            className={styles.button}
            disabled={isBusy}
            onClick={() => setIsConfirming(false)}
          >
            {labels.back}
          </button>
        </div>
      </div>
    );
  }

  // 적는 단계.
  const nameProblem = problemText("name");
  const commandProblem = problemText("command");
  const envProblem = problemText("envNames") ?? problemText("reservedEnv");
  return (
    <form className={styles.form} onSubmit={goNext} noValidate>
      <h4 className={styles.heading}>{labels.heading}</h4>

      <label className={styles.label} htmlFor={`${idPrefix}-name`}>
        {labels.name}
      </label>
      <input
        id={`${idPrefix}-name`}
        className={styles.input}
        value={draft.name}
        autoComplete="off"
        spellCheck={false}
        aria-describedby={`${idPrefix}-name-hint`}
        aria-invalid={nameProblem !== null}
        onChange={(event) => setDraft({ ...draft, name: event.target.value })}
      />
      <p id={`${idPrefix}-name-hint`} className={nameProblem !== null ? styles.problem : styles.hint}>
        {nameProblem ?? labels.nameHint}
      </p>

      <label className={styles.label} htmlFor={`${idPrefix}-command`}>
        {labels.command}
      </label>
      <input
        id={`${idPrefix}-command`}
        className={`${styles.input} ${styles.mono}`}
        value={draft.command}
        autoComplete="off"
        spellCheck={false}
        aria-describedby={`${idPrefix}-command-hint`}
        aria-invalid={commandProblem !== null}
        onChange={(event) => setDraft({ ...draft, command: event.target.value })}
      />
      <p
        id={`${idPrefix}-command-hint`}
        className={commandProblem !== null ? styles.problem : styles.hint}
      >
        {commandProblem ?? labels.commandHint}
      </p>

      <label className={styles.label} htmlFor={`${idPrefix}-env`}>
        {labels.envNames}
      </label>
      <input
        id={`${idPrefix}-env`}
        className={`${styles.input} ${styles.mono}`}
        value={draft.envNames}
        autoComplete="off"
        spellCheck={false}
        aria-describedby={`${idPrefix}-env-hint`}
        aria-invalid={envProblem !== null}
        onChange={(event) => setDraft({ ...draft, envNames: event.target.value })}
      />
      <p id={`${idPrefix}-env-hint`} className={envProblem !== null ? styles.problem : styles.hint}>
        {envProblem ?? labels.envHint}
      </p>

      <label className={styles.check}>
        <input
          type="checkbox"
          checked={draft.usesNetwork}
          onChange={(event) => setDraft({ ...draft, usesNetwork: event.target.checked })}
        />
        <span>
          {labels.usesNetwork}
          <span className={styles.checkHint}>{labels.usesNetworkHint}</span>
        </span>
      </label>

      <div className={styles.actions}>
        <button type="submit" className={styles.primaryButton}>
          {labels.next}
        </button>
        <button type="button" className={styles.button} onClick={onCancel}>
          {labels.cancel}
        </button>
      </div>
    </form>
  );
}
