/**
 * @file ToolsWindowBody.tsx
 * @description 도구 창(FW-06)의 내용 — 등록된 내장 도구를 묶음별로 보이고, 등급이 어떻게 정해지는지 알립니다(시안 WTools).
 * @module features/tools/components/tools-window/ToolsWindowBody
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { BuiltinToolTable } from "@/features/tools/components/builtin-tool-table/BuiltinToolTable";
import { useTools } from "@/features/tools/hooks/useTools";
import { groupTools } from "@/features/tools/lib/toolView";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ToolsWindowBody.module.css";

type ToolsWindowBodyProps = {
  /** 승인과 권한 창을 엽니다(등급마다 수행하는 방식). */
  onOpenApprovals: () => void;
};

/**
 * 도구 창의 내용을 그립니다.
 * @param {ToolsWindowBodyProps} props - 승인과 권한 창을 여는 함수
 * @returns {ReactNode} 내장 도구의 표, 안내, 승인과 권한 창으로 가는 단추
 */
export function ToolsWindowBody({ onOpenApprovals }: ToolsWindowBodyProps): ReactNode {
  const { strings } = useLocale();
  const { tools, noticeCode } = useTools();
  const labels = strings.tools.window;
  const notices = strings.tools.notices;

  return (
    <div>
      <h3 className={styles.heading}>{labels.builtinHeading}</h3>
      {tools === null && noticeCode === null && <p className={styles.muted}>{labels.loading}</p>}
      {tools !== null && <BuiltinToolTable rows={groupTools(tools)} />}
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(notices, noticeCode, notices.fallback)}
        </p>
      )}
      <p className={styles.note}>
        {labels.note}
        <span className={styles.noteLine}>{labels.externalNote}</span>
      </p>
      <button type="button" className={styles.link} onClick={onOpenApprovals}>
        {labels.openApprovals}
      </button>
    </div>
  );
}
