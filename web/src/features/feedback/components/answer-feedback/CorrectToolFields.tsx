/**
 * @file CorrectToolFields.tsx
 * @description 고쳐 쓰는 칸의 올바른 도구 호출 — 불렀어야 하는 도구를 고르고, 넘겼어야 하는 값을 적습니다(TR-09).
 * @module features/feedback/components/answer-feedback/CorrectToolFields
 */

"use client";

import { useId, type ReactNode } from "react";

import {
  TOOL_NOT_GIVEN,
  takesArguments,
  type ToolCallDraft,
} from "@/features/feedback/lib/correctedTool";
import { MAX_TOOL_ARGUMENTS_LENGTH, NO_TOOL_NAME } from "@/features/feedback/types/feedback";
import { useTools } from "@/features/tools/hooks/useTools";
import { useLocale } from "@/i18n/useLocale";

import styles from "./AnswerFeedback.module.css";

type CorrectToolFieldsProps = {
  /** 적는 중인 값 */
  draft: ToolCallDraft;
  /** 넘길 값의 모양이 틀렸는지. 틀렸으면 안내를 보입니다. */
  isInvalid: boolean;
  onChange: (draft: ToolCallDraft) => void;
};

/**
 * 올바른 도구를 고르는 칸과 넘길 값을 적는 칸을 그립니다.
 * @param {CorrectToolFieldsProps} props - 적는 중인 값, 값의 모양이 틀렸는지, 바꾸기
 * @returns {ReactNode} 고르는 칸과 적는 칸
 */
export function CorrectToolFields({
  draft,
  isInvalid,
  onChange,
}: CorrectToolFieldsProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.answer.form.tool;
  const selectId = useId();
  const argumentsId = useId();
  const hintId = useId();
  const { tools } = useTools();

  // 앞서 남긴 도구가 지금의 목록에 없으면(예: MCP 서버의 도구) 그 이름을 그대로 한 줄 더합니다.
  const listed = tools ?? [];
  const isPreset = draft.name === TOOL_NOT_GIVEN || draft.name === NO_TOOL_NAME;
  const isListed = listed.some((tool) => tool.name === draft.name);
  const showsOwnName = !isPreset && !isListed;
  const showsArguments = takesArguments(draft.name);

  return (
    <div className={styles.toolFields}>
      <label className={styles.formLabel} htmlFor={selectId}>
        {labels.label}
      </label>
      <select
        id={selectId}
        className={styles.select}
        value={draft.name}
        onChange={(event) => onChange({ ...draft, name: event.target.value })}
      >
        <option value={TOOL_NOT_GIVEN}>{labels.notGiven}</option>
        <option value={NO_TOOL_NAME}>{labels.none}</option>
        {showsOwnName && <option value={draft.name}>{draft.name}</option>}
        {listed.map((tool) => (
          <option key={tool.name} value={tool.name}>
            {t("feedback.answer.form.tool.option", { title: tool.title, name: tool.name })}
          </option>
        ))}
      </select>

      {showsArguments && (
        <>
          <label className={styles.formLabel} htmlFor={argumentsId}>
            {labels.arguments}
          </label>
          <textarea
            id={argumentsId}
            className={`${styles.input} ${styles.code}`}
            value={draft.argumentsText}
            maxLength={MAX_TOOL_ARGUMENTS_LENGTH}
            rows={2}
            spellCheck={false}
            placeholder={labels.argumentsPlaceholder}
            aria-invalid={isInvalid}
            aria-describedby={isInvalid ? hintId : undefined}
            onChange={(event) => onChange({ ...draft, argumentsText: event.target.value })}
          />
          {isInvalid && (
            <p id={hintId} className={styles.formHint} role="alert">
              {labels.invalidArguments}
            </p>
          )}
        </>
      )}
    </div>
  );
}
