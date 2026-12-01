/**
 * @file GradeTable.tsx
 * @description 승인과 권한 창의 등급 탭 — 등급마다 수행하는 방식을 알립니다(시안 WPerms).
 * @module features/approval/components/grade-table/GradeTable
 */

"use client";

import type { ReactNode } from "react";

import { GRADE_ROWS, type GradeRowId } from "@/features/approval/types/approval";
import { useLocale } from "@/i18n/useLocale";

import styles from "./GradeTable.module.css";

/** 등급의 이름에 입히는 색. */
const NAME_CLASSES: Readonly<Record<GradeRowId, string>> = {
  direct: styles.ok,
  grade2: styles.warn,
  grade3: styles.danger,
  grade4: styles.muted,
};

type GradeTableProps = {
  /** 도구 창을 엽니다(도구별 기본 등급). */
  onOpenTools: () => void;
};

/**
 * 등급 표를 그립니다.
 * @param {GradeTableProps} props - 도구 창을 여는 함수
 * @returns {ReactNode} 등급과 수행하는 방식의 표, 안내, 도구 창으로 가는 단추
 */
export function GradeTable({ onOpenTools }: GradeTableProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.approval.window.grades;

  return (
    <>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col" className={styles.head}>
              {labels.columns.grade}
            </th>
            <th scope="col" className={styles.head}>
              {labels.columns.way}
            </th>
          </tr>
        </thead>
        <tbody>
          {GRADE_ROWS.map((rowId) => (
            <tr key={rowId} className={styles.row}>
              <th scope="row" className={`${styles.name} ${NAME_CLASSES[rowId]}`}>
                {labels.rows[rowId].name}
              </th>
              <td className={styles.way}>
                {labels.rows[rowId].way}
                <span className={styles.examples}>{labels.rows[rowId].examples}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className={styles.note}>{labels.note}</p>
      <button type="button" className={styles.link} onClick={onOpenTools}>
        {labels.openTools}
      </button>
    </>
  );
}
