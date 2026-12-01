/**
 * @file BuiltinToolTable.tsx
 * @description 도구 창의 내장 도구 표 — 묶음마다 기본 등급과 등급이 올라가는 경우, 속한 도구를 보입니다(시안 WTools).
 * @module features/tools/components/builtin-tool-table/BuiltinToolTable
 */

"use client";

import type { ReactNode } from "react";

import { gradeRange, gradeTone } from "@/features/tools/lib/toolView";
import type { GradeTone, ToolGroupRow } from "@/features/tools/types/tool";
import { useLocale } from "@/i18n/useLocale";

import styles from "./BuiltinToolTable.module.css";

/** 금지 등급의 숫자. 금지 목록의 줄에 적습니다. */
const FORBIDDEN_GRADE = 4;

/** 등급의 숫자에 입히는 색. */
const TONE_CLASSES: Readonly<Record<GradeTone, string>> = {
  ok: styles.ok,
  warn: styles.warn,
  danger: styles.danger,
  muted: styles.muted,
};

type BuiltinToolTableProps = {
  /** 묶음의 줄(표에 놓는 순서대로) */
  rows: ToolGroupRow[];
};

/**
 * 내장 도구의 표를 그립니다.
 * @param {BuiltinToolTableProps} props - 묶음의 줄
 * @returns {ReactNode} 묶음, 기본 등급, 올라가는 경우의 표
 */
export function BuiltinToolTable({ rows }: BuiltinToolTableProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.tools.window;

  return (
    <table className={styles.table} aria-label={labels.tableLabel}>
      <thead>
        <tr>
          <th scope="col" className={styles.head}>
            {labels.columns.group}
          </th>
          <th scope="col" className={styles.head}>
            {labels.columns.grade}
          </th>
          <th scope="col" className={styles.head}>
            {labels.columns.raises}
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const group = labels.groups[row.group];
          return (
            <tr key={row.group} className={styles.row}>
              <th scope="row" className={styles.group}>
                {group.name}
              </th>
              <td className={`${styles.grade} ${TONE_CLASSES[gradeTone(row.maxGrade)]}`}>
                {gradeRange(row)}
              </td>
              <td className={styles.raises}>
                {group.raises}
                <ul className={styles.tools} aria-label={t("tools.window.toolsOf", { group: group.name })}>
                  {row.tools.map((tool) => (
                    <li key={tool.name} className={styles.tool}>
                      {tool.title}
                      <span className={`${styles.toolGrade} ${TONE_CLASSES[gradeTone(tool.baseGrade)]}`}>
                        {tool.baseGrade}
                      </span>
                    </li>
                  ))}
                </ul>
              </td>
            </tr>
          );
        })}
        <tr className={styles.row}>
          <th scope="row" className={styles.group}>
            {labels.forbidden.name}
          </th>
          <td className={`${styles.grade} ${styles.muted}`}>{FORBIDDEN_GRADE}</td>
          <td className={`${styles.raises} ${styles.muted}`}>{labels.forbidden.raises}</td>
        </tr>
      </tbody>
    </table>
  );
}
