/**
 * @file McpReview.tsx
 * @description MCP 서버 검토 화면 — 서버의 실행 명령과 도구의 정의 전문을 보이고, 도구마다 쓸지와 등급을 정해 검토를 마칩니다.
 * @module features/mcp/components/mcp-review/McpReview
 */

"use client";

import { useState, type ReactNode } from "react";

import { McpToolRow } from "@/features/mcp/components/mcp-review/McpToolRow";
import {
  buildReviewItems,
  commandLine,
  initialChoice,
  reviewOrder,
} from "@/features/mcp/lib/mcpView";
import type { McpChoice, McpChoices, McpReviewItem, McpServer } from "@/features/mcp/types/mcp";
import { useLocale } from "@/i18n/useLocale";

import styles from "./McpReview.module.css";

type McpReviewProps = {
  server: McpServer;
  /** 요청의 답을 기다리는 중인지 */
  isBusy: boolean;
  /** 검토를 마칩니다. 반영했으면 true */
  onSave: (tools: McpReviewItem[]) => Promise<boolean>;
  /** PC 밖 통신 표시를 바꿉니다. */
  onSetUsesNetwork: (usesNetwork: boolean) => void;
  /** 목록으로 돌아갑니다. */
  onBack: () => void;
};

/**
 * 서버 하나의 검토 화면을 그립니다.
 * @param {McpReviewProps} props - 서버, 잠금 여부, 저장과 돌아가기
 * @returns {ReactNode} 서버 정보, 도구의 목록, 검토 마치기 단추
 */
export function McpReview({
  server,
  isBusy,
  onSave,
  onSetUsesNetwork,
  onBack,
}: McpReviewProps): ReactNode {
  const { strings, t } = useLocale();
  // 사용자가 이번에 고친 것만 담습니다. 고치지 않은 도구는 지금 상태에서 정해지는 값을 씁니다.
  const [choices, setChoices] = useState<McpChoices>({});
  const labels = strings.tools.mcp.review;
  const formLabels = strings.tools.mcp.form;
  const items = buildReviewItems(server, choices);

  const choose = (toolName: string, choice: McpChoice): void => {
    setChoices({ ...choices, [toolName]: choice });
  };
  /** 검토를 보내고, 반영되면 목록으로 돌아갑니다. 받아들여지지 않으면 고르던 것을 그대로 둡니다. */
  const save = async (): Promise<void> => {
    const isSaved = await onSave(items);
    if (isSaved) {
      onBack();
    }
  };

  return (
    <div>
      <div className={styles.header}>
        <h4 className={styles.heading}>{t("tools.mcp.review.heading", { name: server.name })}</h4>
        <button type="button" className={styles.button} onClick={onBack}>
          {labels.back}
        </button>
      </div>

      <p className={styles.caption}>
        {t("tools.mcp.review.reported", {
          name: server.reportedName ?? labels.unknown,
          version: server.reportedVersion ?? labels.unknown,
        })}
      </p>
      <p className={styles.caption}>{labels.command}</p>
      <p className={styles.command}>{commandLine(server)}</p>
      <label className={styles.check}>
        <input
          type="checkbox"
          checked={server.usesNetwork}
          disabled={isBusy}
          onChange={(event) => onSetUsesNetwork(event.target.checked)}
        />
        <span>
          {formLabels.usesNetwork}
          <span className={styles.checkHint}>{formLabels.usesNetworkHint}</span>
        </span>
      </label>

      <p className={styles.intro}>{labels.intro}</p>
      {server.tools.length === 0 && <p className={styles.caption}>{labels.empty}</p>}
      <ul className={styles.list} aria-label={labels.toolsLabel}>
        {reviewOrder(server).map((tool) => (
          <McpToolRow
            key={tool.name}
            tool={tool}
            choice={choices[tool.name] ?? initialChoice(tool)}
            isBusy={isBusy}
            onChoose={choose}
          />
        ))}
      </ul>

      <div className={styles.footer}>
        <span className={styles.pending} role="status">
          {t("tools.mcp.review.pending", { count: items.length })}
        </span>
        <button
          type="button"
          className={styles.primaryButton}
          disabled={isBusy || items.length === 0}
          onClick={() => void save()}
        >
          {labels.save}
        </button>
      </div>
    </div>
  );
}
