/**
 * @file SettingRow.tsx
 * @description 설정 창의 한 줄 — 왼쪽에 이름, 오른쪽에 고르는 칸, 켜고 끄는 칸, 미는 칸, 시각을 적는 칸이나 바꿀 수 없는 값을 놓습니다(시안 WSettings의 .sr).
 * @module features/settings/components/setting-row/SettingRow
 */

import type { CSSProperties, ReactNode } from "react";

import styles from "./SettingRow.module.css";

const PERCENT = 100;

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

type CheckRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 켜져 있는지 */
  isChecked: boolean;
  /** 바꾸지 못하게 막을지 */
  isDisabled: boolean;
  /** 켜거나 껐을 때 */
  onChange: (isChecked: boolean) => void;
};

/**
 * 켜고 끄는 칸이 있는 설정 한 줄을 그립니다.
 * @param {CheckRowProps} props - 이름, 켜져 있는지, 바꾸는 함수
 * @returns {ReactNode} 설정 한 줄
 */
export function CheckRow({ label, isChecked, isDisabled, onChange }: CheckRowProps): ReactNode {
  return (
    <label className={styles.row}>
      <span className={styles.label}>{label}</span>
      <input
        className={styles.check}
        type="checkbox"
        checked={isChecked}
        disabled={isDisabled}
        onChange={(event) => onChange(event.target.checked)}
      />
    </label>
  );
}

type RangeRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 이름 옆에 보이는 지금의 값(예: 80%) */
  valueText: string;
  /** 지금의 값 */
  value: number;
  /** 고를 수 있는 가장 작은 값과 가장 큰 값 */
  range: { min: number; max: number };
  /** 미는 동안. 값이 바뀔 때마다 부릅니다. */
  onPreview: (value: number) => void;
  /** 손을 뗐을 때. 저장은 여기서 합니다. */
  onCommit: (value: number) => void;
};

/**
 * 미는 칸이 있는 설정 한 줄을 그립니다. 미는 동안에는 저장하지 않고, 손을 떼거나 칸을 떠날 때 알립니다.
 * @param {RangeRowProps} props - 이름, 값, 범위, 미는 동안과 손을 뗐을 때의 함수
 * @returns {ReactNode} 설정 한 줄
 */
export function RangeRow({
  label,
  valueText,
  value,
  range,
  onPreview,
  onCommit,
}: RangeRowProps): ReactNode {
  const commit = (input: HTMLInputElement): void => onCommit(Number(input.value));
  // 미는 칸의 채운 길이. 스타일이 이 값까지를 강조색으로 칠합니다.
  const span = range.max - range.min;
  const filledPercent = span > 0 ? ((value - range.min) / span) * PERCENT : 0;
  const fillStyle = { "--frd-range-fill": `${filledPercent}%` } as CSSProperties;

  return (
    <label className={styles.row}>
      <span className={styles.label}>
        {label} <span className={styles.amount}>{valueText}</span>
      </span>
      <input
        className={styles.range}
        type="range"
        min={range.min}
        max={range.max}
        step={1}
        value={value}
        style={fillStyle}
        aria-valuetext={valueText}
        onChange={(event) => onPreview(Number(event.target.value))}
        onPointerUp={(event) => commit(event.currentTarget)}
        onKeyUp={(event) => commit(event.currentTarget)}
        onBlur={(event) => commit(event.currentTarget)}
      />
    </label>
  );
}

/** 시각을 적는 칸이 내는 글의 모양(HH:MM). */
const CLOCK_TEXT = /^\d{2}:\d{2}$/;

type TimeRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 지금의 시각(HH:MM) */
  value: string;
  /** 다른 시각을 적고 칸을 떠났을 때 */
  onChange: (value: string) => void;
};

/**
 * 시각을 적는 칸이 있는 설정 한 줄을 그립니다. 적는 동안에는 저장하지 않고, 칸을 떠날 때 한 번 알립니다.
 * @param {TimeRowProps} props - 이름, 시각, 바꾸는 함수
 * @returns {ReactNode} 설정 한 줄
 */
export function TimeRow({ label, value, onChange }: TimeRowProps): ReactNode {
  const commit = (input: HTMLInputElement): void => {
    // 다 적지 않고 떠났으면 지금의 시각으로 되돌립니다.
    if (!CLOCK_TEXT.test(input.value)) {
      input.value = value;
      return;
    }
    if (input.value !== value) {
      onChange(input.value);
    }
  };

  return (
    <label className={styles.row}>
      <span className={styles.label}>{label}</span>
      <input
        key={value}
        className={styles.time}
        type="time"
        defaultValue={value}
        onBlur={(event) => commit(event.target)}
      />
    </label>
  );
}

type ActionRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 이름 아래에 작게 적는 설명 */
  hint?: string;
  /** 단추의 글 */
  action: string;
  /** 누르지 못하게 막을지 */
  isDisabled: boolean;
  /** 단추를 눌렀을 때 */
  onAction: () => void;
};

/**
 * 누르는 단추가 있는 설정 한 줄을 그립니다.
 * @param {ActionRowProps} props - 이름, 설명, 단추의 글, 누르는 함수
 * @returns {ReactNode} 설정 한 줄
 */
export function ActionRow({
  label,
  hint,
  action,
  isDisabled,
  onAction,
}: ActionRowProps): ReactNode {
  return (
    <div className={styles.row}>
      <span className={styles.label}>
        {label}
        {hint !== undefined && <span className={styles.hint}>{hint}</span>}
      </span>
      <button type="button" className={styles.action} disabled={isDisabled} onClick={onAction}>
        {action}
      </button>
    </div>
  );
}

type InfoRowProps = {
  /** 줄의 이름 */
  label: string;
  /** 이름 아래에 작게 적는 설명 */
  hint?: string;
  /** 오른쪽에 보이는, 바꿀 수 없는 값 */
  value: string;
};

/**
 * 바꿀 수 없는 값을 보이는 설정 한 줄을 그립니다.
 * @param {InfoRowProps} props - 이름, 설명, 값
 * @returns {ReactNode} 설정 한 줄
 */
export function InfoRow({ label, hint, value }: InfoRowProps): ReactNode {
  return (
    <div className={styles.row}>
      <span className={styles.label}>
        {label}
        {hint !== undefined && <span className={styles.hint}>{hint}</span>}
      </span>
      <span className={styles.value}>{value}</span>
    </div>
  );
}
