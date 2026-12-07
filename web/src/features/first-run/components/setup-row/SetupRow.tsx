/**
 * @file SetupRow.tsx
 * @description 첫 설정 창의 한 줄 — 점검 줄(이름과 값)과 모델 줄(이름, 모델, 크기, 상태)을 그립니다.
 * @module features/first-run/components/setup-row/SetupRow
 */

import type { ReactNode } from "react";

import type { RowTone } from "@/features/first-run/lib/setupView";

import styles from "./SetupRow.module.css";

const TONE_CLASSES: Readonly<Record<RowTone, string>> = {
  ok: styles.toneOk,
  warn: styles.toneWarn,
  muted: styles.toneMuted,
  plain: styles.tonePlain,
};

type SetupRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 값의 글 */
  value: string;
  /** 값에 입히는 색 */
  tone: RowTone;
};

/**
 * 이름과 값이 있는 줄을 그립니다.
 * @param {SetupRowProps} props - 이름, 값, 값의 색
 * @returns {ReactNode} 한 줄
 */
export function SetupRow({ label, value, tone }: SetupRowProps): ReactNode {
  return (
    <div className={styles.row}>
      <span className={styles.label}>{label}</span>
      <span className={`${styles.value} ${TONE_CLASSES[tone]}`}>{value}</span>
    </div>
  );
}

export type ModelRowContent = {
  /** 줄의 이름(주 대화, 음성 인식, 음성 합성) */
  label: string;
  /** 모델의 이름 */
  name: string;
  /** 파일의 크기. 모르면 빈 글 */
  size: string;
  /** 상태의 글 */
  state: string;
  /** 상태에 입히는 색 */
  tone: RowTone;
};

type ModelRowProps = {
  /** 줄에 적을 내용 */
  content: ModelRowContent;
};

/**
 * 모델 한 줄을 그립니다.
 * @param {ModelRowProps} props - 줄에 적을 내용
 * @returns {ReactNode} 한 줄
 */
export function ModelRow({ content }: ModelRowProps): ReactNode {
  return (
    <div className={styles.modelRow}>
      <span className={styles.label}>{content.label}</span>
      <span className={styles.name}>{content.name}</span>
      <span className={styles.size}>{content.size}</span>
      <span className={TONE_CLASSES[content.tone]}>{content.state}</span>
    </div>
  );
}
