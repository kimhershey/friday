/**
 * @file MaskedText.tsx
 * @description 가린 글 한 줄 — 누가 한 말인지와, 가린 곳을 눈에 띄게 한 글을 그립니다(시안 WData의 미리 보기).
 * @module features/feedback/components/export-panel/MaskedText
 */

import type { ReactNode } from "react";

import type { MaskSegment } from "@/features/feedback/types/export";

import styles from "./ExportPanel.module.css";

type MaskedTextProps = {
  /** 줄 머리의 이름("나: ", "프라이데이: ") */
  speaker: string;
  segments: readonly MaskSegment[];
};

/**
 * 가린 글 한 줄을 그립니다. 가린 토막은 묶음에 적힐 꼬리표 그대로 보입니다.
 * @param {MaskedTextProps} props - 말한 쪽과 글의 토막들
 * @returns {ReactNode} 한 줄
 */
export function MaskedText({ speaker, segments }: MaskedTextProps): ReactNode {
  return (
    <div className={styles.line}>
      {speaker}
      {segments.map((segment, index) => {
        // 토막은 순서가 바뀌지 않으므로 자리의 번호를 열쇠로 씁니다.
        const key = `${index}-${segment.mask ?? "text"}`;
        if (segment.mask === null) {
          return <span key={key}>{segment.text}</span>;
        }
        return (
          <mark key={key} className={styles.mask}>
            {segment.text}
          </mark>
        );
      })}
    </div>
  );
}
