/**
 * @file HudDock.tsx
 * @description 메뉴 단추와 최소화 단추의 줄입니다. 주 화면의 오른쪽 위에 놓이고, 판마다 창을 따로 띄울 때는 작은 창 하나를 차지합니다.
 * @module features/hud/components/hud-dock/HudDock
 */

"use client";

import type { ReactNode } from "react";

import { Icon } from "@/common/components/icon/Icon";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HudDock.module.css";

type HudDockProps = {
  /** 메뉴가 열려 있는지 */
  isMenuOpen: boolean;
  /** 메뉴 단추를 눌렀을 때. 메뉴를 열거나 닫습니다. */
  onToggleMenu: () => void;
  /** 최소화 단추를 눌렀을 때. 화면을 최소화·음성 모드로 바꿉니다. */
  onMinimize: () => void;
};

/**
 * 메뉴 단추와 최소화 단추를 그립니다.
 * @param {HudDockProps} props - 메뉴가 열려 있는지와 두 단추의 동작
 * @returns {ReactNode} 단추 줄
 */
export function HudDock({ isMenuOpen, onToggleMenu, onMinimize }: HudDockProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.hud;

  return (
    <div className={styles.dock} data-solid>
      <button
        type="button"
        className={styles.button}
        aria-expanded={isMenuOpen}
        onClick={onToggleMenu}
      >
        <Icon name="grid" />
        {labels.menuButton}
      </button>
      <span className={styles.divider} aria-hidden="true" />
      <button type="button" className={styles.button} onClick={onMinimize}>
        <Icon name="shrink" />
        {labels.minimizeButton}
      </button>
    </div>
  );
}
