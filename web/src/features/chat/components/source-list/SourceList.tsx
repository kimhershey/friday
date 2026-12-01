/**
 * @file SourceList.tsx
 * @description 대화 판의 출처 목록 — 답을 만들 때 찾아본 웹 자료의 이름과 주소를 답 아래에 링크로 적습니다(WB-01).
 * @module features/chat/components/source-list/SourceList
 */

"use client";

import type { ReactNode } from "react";

import { sourceHost } from "@/features/chat/lib/sources";
import type { SourceLink } from "@/features/chat/types/chat";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SourceList.module.css";

type SourceListProps = {
  /** 답을 만들 때 찾아본 웹 자료 */
  sources: readonly SourceLink[];
};

/**
 * 출처를 한 줄에 하나씩 링크로 그립니다. 링크는 새 창에서 엽니다.
 * @param {SourceListProps} props - 찾아본 웹 자료
 * @returns {ReactNode} 출처 목록
 */
export function SourceList({ sources }: SourceListProps): ReactNode {
  const { strings } = useLocale();

  return (
    <div className={styles.sources}>
      <div className={styles.caption}>{strings.chat.sources.caption}</div>
      <ol className={styles.list}>
        {sources.map((source) => (
          <li key={source.url} className={styles.item}>
            <a
              className={styles.link}
              href={source.url}
              target="_blank"
              rel="noopener noreferrer"
              title={source.url}
            >
              <span className={styles.title}>{source.title}</span>
              <span className={styles.host}>{sourceHost(source.url)}</span>
            </a>
          </li>
        ))}
      </ol>
    </div>
  );
}
