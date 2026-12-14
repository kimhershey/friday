/**
 * @file ThemeCards.tsx
 * @description 설정 창의 화면 탭 — 테마를 작은 그림이 붙은 카드에서 고르는 줄입니다(시안 3판, UI-20).
 * @module features/settings/components/screen-tab/ThemeCards
 */

"use client";

import { useId, type ReactNode } from "react";

import { THEME_CHOICES, type ThemeChoice } from "@/common/theme/themes";

import styles from "./ScreenTab.module.css";

/** 테마마다 카드에 그리는 작은 그림의 모양. */
const PREVIEW_CLASSES: Readonly<Record<ThemeChoice, string>> = {
  dark: styles.previewDark,
  light: styles.previewLight,
  os: styles.previewOs,
};

type ThemeCardsProps = {
  /** 줄의 이름 */
  label: string;
  /** 테마마다 카드에 적는 이름 */
  names: Readonly<Record<ThemeChoice, string>>;
  /** 지금 고른 테마 */
  value: ThemeChoice;
  /** 고르지 못하게 막을지 */
  isDisabled: boolean;
  /** 테마를 골랐을 때 */
  onChange: (theme: ThemeChoice) => void;
};

/**
 * 테마를 고르는 카드 줄을 그립니다. 카드는 하나만 고르는 단추 묶음이라 화살표 키로도 옮깁니다.
 * @param {ThemeCardsProps} props - 줄의 이름, 카드의 이름, 고른 값, 막을지, 고르는 함수
 * @returns {ReactNode} 카드 줄
 */
export function ThemeCards({
  label,
  names,
  value,
  isDisabled,
  onChange,
}: ThemeCardsProps): ReactNode {
  const groupName = useId();

  return (
    <fieldset className={styles.choiceGroup} disabled={isDisabled}>
      <legend className={styles.choiceLegend}>{label}</legend>
      <div className={styles.cards}>
        {THEME_CHOICES.map((choice) => (
          <label key={choice} className={styles.card}>
            <input
              className={styles.choiceInput}
              type="radio"
              name={groupName}
              value={choice}
              checked={value === choice}
              onChange={() => onChange(choice)}
            />
            <span className={`${styles.preview} ${PREVIEW_CLASSES[choice]}`} aria-hidden="true">
              <span className={styles.previewBar} />
              <span className={styles.previewDot} />
            </span>
            <span className={styles.cardName}>{names[choice]}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
