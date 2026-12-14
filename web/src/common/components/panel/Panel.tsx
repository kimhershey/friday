/**
 * @file Panel.tsx
 * @description 주 화면의 판 하나의 틀입니다. 제목 줄과 모서리 꺾쇠를 그립니다. 판을 따로 띄운 창에서는 제목 줄이 창을 옮기는 손잡이이고, 단추로 내용을 접습니다.
 * @module common/components/panel/Panel
 */

"use client";

import type { ReactNode } from "react";

import { usePanelFold } from "@/common/components/panel/PanelFoldContext";

import styles from "./Panel.module.css";

type PanelProps = {
  /** 판의 제목. 제목 요소의 id로도 씁니다. */
  titleId: string;
  /** 제목 글자 */
  title: string;
  /** 제목 줄 오른쪽에 놓는 짧은 상태 글자 */
  aside?: ReactNode;
  children: ReactNode;
};

/**
 * 접고 펴는 단추의 그림(꺾쇠)을 그립니다. 접혀 있으면 아래를, 펴져 있으면 위를 가리킵니다.
 * @param {{ isFolded: boolean }} props - 접혀 있는지
 * @returns {ReactNode} 꺾쇠
 */
function FoldIcon({ isFolded }: { isFolded: boolean }): ReactNode {
  const path = isFolded ? "M2 4l4 4 4-4" : "M2 8l4-4 4 4";
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path d={path} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

/**
 * 제목 줄이 있는 판을 그립니다. 판을 따로 띄운 창에서는 제목 줄의 단추로 내용을 접고 폅니다(UX-02).
 * @param {PanelProps} props - 제목, 제목 줄 오른쪽 글자, 내용
 * @returns {ReactNode} 판
 */
export function Panel({ titleId, title, aside, children }: PanelProps): ReactNode {
  const fold = usePanelFold();
  const isFolded = fold?.isFolded ?? false;
  const asideElement = aside !== undefined && <span className={styles.aside}>{aside}</span>;

  return (
    <section className={styles.panel} aria-labelledby={titleId} data-solid>
      {/* 판을 따로 띄운 창에서는 제목 줄을 잡아 창을 옮깁니다(UX-02). */}
      <div className={styles.header} data-window-drag>
        <h2 id={titleId} className={styles.title}>
          {title}
        </h2>
        {fold === null && asideElement}
        {fold !== null && (
          <span className={styles.tools}>
            {asideElement}
            <button
              type="button"
              className={styles.foldButton}
              aria-expanded={!isFolded}
              aria-label={isFolded ? fold.labels.unfold : fold.labels.fold}
              title={isFolded ? fold.labels.unfold : fold.labels.fold}
              onClick={fold.onToggle}
            >
              <FoldIcon isFolded={isFolded} />
            </button>
          </span>
        )}
      </div>
      {/* 접어도 내용의 상태(적던 글 등)는 남도록, 지우지 않고 감춥니다. */}
      <div className={styles.body} hidden={isFolded}>
        {children}
      </div>
    </section>
  );
}
