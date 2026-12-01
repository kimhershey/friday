/**
 * @file OperatingWindowMark.tsx
 * @description 프라이데이가 방금 다룬 창에 테두리와 "프라이데이 조작 중" 꼬리표를 그립니다(UI-16, 시안 Hud).
 * @module features/operating-mark/components/operating-window-mark/OperatingWindowMark
 *
 * 입력은 받지 않습니다. 창이 이 화면에 걸치지 않으면(다른 모니터의 창) 아무것도 그리지 않습니다.
 */

"use client";

import type { CSSProperties, ReactNode } from "react";

import { useScreenView } from "@/features/operating-mark/hooks/useScreenView";
import {
  LABEL_HEIGHT,
  displayName,
  toFrameBox,
} from "@/features/operating-mark/lib/operatingFrame";
import type { OperatingWindow } from "@/features/operating-mark/types/operatingMark";
import { useLocale } from "@/i18n/useLocale";

import styles from "./OperatingWindowMark.module.css";

/** 꼬리표를 테두리 안쪽에 둘 때 테두리에서 띄우는 거리(CSS 화소). */
const INSIDE_OFFSET = 6;

type OperatingWindowMarkProps = {
  /** 표시할 창. 없으면 그리지 않습니다. */
  target: OperatingWindow | null;
};

/**
 * 조작 중인 창의 테두리와 꼬리표를 그립니다.
 * @param {OperatingWindowMarkProps} props - 표시할 창
 * @returns {ReactNode} 테두리와 꼬리표. 그릴 것이 없으면 null
 */
export function OperatingWindowMark({ target }: OperatingWindowMarkProps): ReactNode {
  const { t } = useLocale();
  const view = useScreenView(target !== null);
  if (target === null || view === null) {
    return null;
  }
  const box = toFrameBox(target, view);
  if (box === null) {
    return null;
  }

  const frameStyle: CSSProperties = {
    left: box.left,
    top: box.top,
    width: box.width,
    height: box.height,
  };
  const labelTop = box.isLabelInside ? box.top + INSIDE_OFFSET : box.top - LABEL_HEIGHT;
  const labelLeft = box.isLabelInside ? box.left + INSIDE_OFFSET : box.left;
  const labelStyle: CSSProperties = { left: labelLeft, top: labelTop };

  return (
    <div className={styles.layer}>
      <div className={styles.frame} style={frameStyle} aria-hidden="true">
        <span className={`${styles.corner} ${styles.cornerTopLeft}`} />
        <span className={`${styles.corner} ${styles.cornerTopRight}`} />
        <span className={`${styles.corner} ${styles.cornerBottomLeft}`} />
        <span className={`${styles.corner} ${styles.cornerBottomRight}`} />
      </div>
      <p className={styles.label} style={labelStyle} role="status">
        <span className={styles.dot} aria-hidden="true" />
        {t("operatingMark.label", { name: displayName(target.name) })}
      </p>
    </div>
  );
}
