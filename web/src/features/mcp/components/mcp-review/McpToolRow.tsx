/**
 * @file McpToolRow.tsx
 * @description MCP 서버 검토 화면의 도구 한 줄 — 설명 전문과 입력 형식을 보이고, 쓸지와 등급을 고르게 합니다.
 * @module features/mcp/components/mcp-review/McpToolRow
 */

"use client";

import { useId, type ReactNode } from "react";

import { formatSchema, parseChoice } from "@/features/mcp/lib/mcpView";
import { MCP_GRADES, type McpChoice, type McpTool, type McpToolState } from "@/features/mcp/types/mcp";
import { useLocale } from "@/i18n/useLocale";

import styles from "./McpToolRow.module.css";

/** 도구의 상태에 입히는 색. */
const STATE_STYLES: Readonly<Record<McpToolState, string>> = {
  unreviewed: styles.warn,
  approved: styles.ok,
  excluded: styles.muted,
  changed: styles.danger,
  unusable: styles.muted,
};

type McpToolRowProps = {
  tool: McpTool;
  /** 지금 골라져 있는 값 */
  choice: McpChoice;
  /** 요청의 답을 기다리는 중이면 고르는 칸을 잠급니다. */
  isBusy: boolean;
  /** 고른 값을 알립니다. */
  onChoose: (toolName: string, choice: McpChoice) => void;
};

/**
 * 도구 한 줄을 그립니다.
 * @param {McpToolRowProps} props - 도구, 고른 값, 잠금 여부, 고르기
 * @returns {ReactNode} 도구의 정의와 고르는 칸
 */
export function McpToolRow({ tool, choice, isBusy, onChoose }: McpToolRowProps): ReactNode {
  const { strings, t } = useLocale();
  const selectId = useId();
  const labels = strings.tools.mcp.review;
  const isUnusable = tool.state === "unusable";
  const description = tool.description.trim();

  return (
    <li className={styles.row}>
      <div className={styles.header}>
        <h5 className={styles.name}>{tool.qualifiedName}</h5>
        <span className={`${styles.state} ${STATE_STYLES[tool.state]}`}>
          {labels.states[tool.state]}
        </span>
      </div>
      {tool.title !== null && (
        <p className={styles.caption}>{t("tools.mcp.review.serverTitle", { title: tool.title })}</p>
      )}
      {tool.state === "changed" && <p className={styles.alert}>{labels.changedNote}</p>}

      {/* 설명은 줄이지 않고 그대로 보입니다. 모델이 읽게 될 글입니다. */}
      <p className={styles.description}>{description === "" ? labels.noDescription : description}</p>

      <details className={styles.details}>
        <summary className={styles.summary}>{labels.inputSchema}</summary>
        <pre className={styles.code}>{formatSchema(tool.inputSchema)}</pre>
      </details>
      {tool.annotations !== null && (
        <details className={styles.details}>
          <summary className={styles.summary}>{labels.annotations}</summary>
          <pre className={styles.code}>{formatSchema(tool.annotations)}</pre>
        </details>
      )}

      {isUnusable && <p className={styles.caption}>{labels.unusableNote}</p>}
      {!isUnusable && (
        <div className={styles.choice}>
          <label className={styles.choiceLabel} htmlFor={selectId}>
            {t("tools.mcp.review.choiceLabel", { name: tool.name })}
          </label>
          <select
            id={selectId}
            className={styles.select}
            value={String(choice)}
            disabled={isBusy}
            onChange={(event) => onChoose(tool.name, parseChoice(event.target.value))}
          >
            <option value="undecided">{labels.choices.undecided}</option>
            <option value="exclude">{labels.choices.exclude}</option>
            {MCP_GRADES.map((grade) => (
              <option key={grade} value={String(grade)}>
                {labels.choices[`grade${grade}`]}
              </option>
            ))}
          </select>
        </div>
      )}
    </li>
  );
}
