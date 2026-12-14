/**
 * @file Panel.tsx
 * @description 주 화면의 판 하나의 틀입니다. 둥근 바탕과 제목 줄(아이콘, 제목, 짧은 상태 이름표)을 그립니다. 판을 따로 띄운 창에서는 제목 줄이 창을 옮기는 손잡이이고, 단추로 내용을 접습니다.
 * @module common/components/panel/Panel
 */

"use client";

import type { ReactNode } from "react";

import { Icon, type IconName } from "@/common/components/icon/Icon";
import { usePanelFold } from "@/common/components/panel/PanelFoldContext";

import styles from "./Panel.module.css";

type PanelProps = {
  /** 판의 제목. 제목 요소의 id로도 씁니다. */
  titleId: string;
  /** 제목 글자 */
  title: string;
  /** 제목 앞에 놓는 아이콘 */
  icon?: IconName;
  /** 제목 줄 오른쪽에 놓는 짧은 상태 글자(글자면 둥근 이름표로 그림)나 단추 */
  aside?: ReactNode;
  children: ReactNode;
};

/**
 * 제목 줄이 있는 판을 그립니다. 판을 따로 띄운 창에서는 제목 줄의 단추로 내용을 접고 폅니다(UX-02).
 * @param {PanelProps} props - 제목, 아이콘, 제목 줄 오른쪽 글자, 내용
 * @returns {ReactNode} 판
 */
export function Panel({ titleId, title, icon, aside, children }: PanelProps): ReactNode {
  const fold = usePanelFold();
  const isFolded = fold?.isFolded ?? false;
  // 글자로 받은 상태는 둥근 이름표로, 단추 같은 요소는 그대로 놓는다.
  const asideClassName = typeof aside === "string" ? styles.chip : styles.aside;
  const asideElement = aside !== undefined && <span className={asideClassName}>{aside}</span>;

  return (
    <section className={styles.panel} aria-labelledby={titleId} data-solid>
      {/* 판을 따로 띄운 창에서는 제목 줄을 잡아 창을 옮깁니다(UX-02). */}
      <div className={styles.header} data-window-drag>
        {icon !== undefined && (
          <span className={styles.icon}>
            <Icon name={icon} size={15} />
          </span>
        )}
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
              <Icon name={isFolded ? "chevronDown" : "chevronUp"} size={15} />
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
