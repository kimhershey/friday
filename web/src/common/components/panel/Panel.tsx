/**
 * @file Panel.tsx
 * @description 주 화면의 판 하나의 틀입니다. 제목 줄과 모서리 꺾쇠를 그립니다. 판을 따로 띄운 창에서는 제목 줄이 창을 옮기는 손잡이입니다.
 * @module common/components/panel/Panel
 */

import type { ReactNode } from "react";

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
 * 제목 줄이 있는 판을 그립니다.
 * @param {PanelProps} props - 제목, 제목 줄 오른쪽 글자, 내용
 * @returns {ReactNode} 판
 */
export function Panel({ titleId, title, aside, children }: PanelProps): ReactNode {
  return (
    <section className={styles.panel} aria-labelledby={titleId} data-solid>
      {/* 판을 따로 띄운 창에서는 제목 줄을 잡아 창을 옮깁니다(UX-02). */}
      <div className={styles.header} data-window-drag>
        <h2 id={titleId} className={styles.title}>
          {title}
        </h2>
        {aside !== undefined && <span className={styles.aside}>{aside}</span>}
      </div>
      {children}
    </section>
  );
}
