/**
 * @file SettingRow.tsx
 * @description 설정 창의 한 줄 — 왼쪽에 이름, 오른쪽에 고르는 칸을 놓습니다(시안 WSettings의 .sr).
 * @module features/settings/components/setting-row/SettingRow
 */

import type { ReactNode } from "react";

import styles from "./SettingRow.module.css";

export type SelectOption = {
  /** 저장하는 값 */
  value: string;
  /** 화면에 보이는 이름 */
  label: string;
};

type SelectRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 지금 고른 값 */
  value: string;
  /** 고를 수 있는 값 */
  options: readonly SelectOption[];
  /** 고르지 못하게 막을지 */
  isDisabled: boolean;
  /** 값을 골랐을 때 */
  onChange: (value: string) => void;
};

/**
 * 고르는 칸이 있는 설정 한 줄을 그립니다.
 * @param {SelectRowProps} props - 이름, 값, 고를 수 있는 값, 고르는 함수
 * @returns {ReactNode} 설정 한 줄
 */
export function SelectRow({
  label,
  value,
  options,
  isDisabled,
  onChange,
}: SelectRowProps): ReactNode {
  return (
    <label className={styles.row}>
      <span className={styles.label}>{label}</span>
      <select
        className={styles.select}
        value={value}
        disabled={isDisabled}
        onChange={(event) => onChange(event.target.value)}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}
