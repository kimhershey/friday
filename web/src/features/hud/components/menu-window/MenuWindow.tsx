/**
 * @file MenuWindow.tsx
 * @description 주 화면의 메뉴(HD-04) — 기능 창을 고르는 아이콘 타일의 목록입니다(시안 3판). 아직 열 수 없는 창은 표시만 합니다.
 * @module features/hud/components/menu-window/MenuWindow
 */

"use client";

import type { ReactNode } from "react";

import { Icon, type IconName } from "@/common/components/icon/Icon";
import {
  AVAILABLE_WINDOWS,
  FEATURE_WINDOWS,
  STAGE_TWO_WINDOWS,
  type FeatureWindowId,
} from "@/features/hud/types/windows";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MenuWindow.module.css";

/** 기능 창마다 타일에 그리는 아이콘. */
const WINDOW_ICONS: Readonly<Record<FeatureWindowId, IconName>> = {
  models: "box",
  memory: "bookmark",
  approvals: "shield",
  jobs: "tasks",
  activity: "activity",
  tools: "plug",
  schedules: "alarm",
  trainingData: "database",
  settings: "sliders",
  gesture: "hand",
};

type MenuWindowProps = {
  /** 고른 기능 창을 엽니다. */
  onOpen: (windowId: FeatureWindowId) => void;
};

/**
 * 메뉴의 목록을 그립니다.
 * @param {MenuWindowProps} props - 기능 창 열기
 * @returns {ReactNode} 기능 창 목록
 */
export function MenuWindow({ onOpen }: MenuWindowProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.hud.menu;

  /** 아직 열 수 없는 창에 붙이는 표시를 고릅니다. 열 수 있으면 null */
  const tagOf = (windowId: FeatureWindowId): string | null => {
    if (STAGE_TWO_WINDOWS.includes(windowId)) {
      return labels.tags.stageTwo;
    }
    if (!AVAILABLE_WINDOWS.includes(windowId)) {
      return labels.tags.later;
    }
    return null;
  };

  return (
    <nav aria-label={labels.listLabel}>
      <ul className={styles.list}>
        {FEATURE_WINDOWS.map((windowId) => {
          const tag = tagOf(windowId);
          const item = labels.items[windowId];
          return (
            <li key={windowId}>
              <button
                type="button"
                className={styles.item}
                disabled={tag !== null}
                onClick={() => onOpen(windowId)}
              >
                <span className={styles.icon}>
                  <Icon name={WINDOW_ICONS[windowId]} size={19} />
                </span>
                <span className={styles.text}>
                  <span className={styles.name}>{item.name}</span>
                  <span className={styles.description}>{item.description}</span>
                </span>
                {tag !== null && <span className={styles.tag}>{tag}</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
