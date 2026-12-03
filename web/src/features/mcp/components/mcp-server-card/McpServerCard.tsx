/**
 * @file McpServerCard.tsx
 * @description MCP 서버 탭의 서버 카드 — 이름, 상태, 한 줄 요약, 막은 도구와 단추를 그립니다(시안 WTools의 .cd).
 * @module features/mcp/components/mcp-server-card/McpServerCard
 */

"use client";

import { useState, type ReactNode } from "react";

import { changedTools, serverBadge, unreviewedTools } from "@/features/mcp/lib/mcpView";
import type { McpServer, McpServerBadge, McpTool } from "@/features/mcp/types/mcp";
import { useLocale } from "@/i18n/useLocale";

import styles from "./McpServerCard.module.css";

/** 상태의 종류에 입히는 색. */
const BADGE_STYLES: Readonly<Record<McpServerBadge, string>> = {
  connected: styles.ok,
  idle: styles.muted,
  reviewNeeded: styles.warn,
  disabled: styles.muted,
  failed: styles.danger,
};

export type McpServerCardActions = {
  /** 검토 화면을 엽니다. */
  onReview: (serverId: string) => void;
  /** 서버를 켜거나 끕니다. */
  onSetEnabled: (serverId: string, enabled: boolean) => void;
  /** 도구 목록을 다시 조회합니다. */
  onInspect: (serverId: string) => void;
  /** 서버를 지웁니다. */
  onRemove: (serverId: string) => void;
};

type McpServerCardProps = {
  server: McpServer;
  /** 요청의 답을 기다리는 중이면 단추를 잠급니다. */
  isBusy: boolean;
  actions: McpServerCardActions;
};

type AttentionRowProps = {
  /** "정의가 바뀌어 막은 도구 1개" 같은 글 */
  label: string;
  tools: McpTool[];
  buttonLabel: string;
  isBusy: boolean;
  onReview: () => void;
};

/**
 * 검토가 필요한 도구의 줄을 그립니다.
 * @param {AttentionRowProps} props - 글, 도구들, 단추
 * @returns {ReactNode} 도구의 이름과 검토 단추
 */
function AttentionRow({ label, tools, buttonLabel, isBusy, onReview }: AttentionRowProps): ReactNode {
  return (
    <div className={styles.attention}>
      <span className={styles.attentionText}>
        {label}
        <span className={styles.toolNames}>{tools.map((tool) => tool.qualifiedName).join(", ")}</span>
      </span>
      <button type="button" className={styles.button} disabled={isBusy} onClick={onReview}>
        {buttonLabel}
      </button>
    </div>
  );
}

/**
 * 서버 카드 하나를 그립니다.
 * @param {McpServerCardProps} props - 서버, 잠금 여부, 동작
 * @returns {ReactNode} 서버 카드
 */
export function McpServerCard({ server, isBusy, actions }: McpServerCardProps): ReactNode {
  const { strings, t } = useLocale();
  const [isRemoving, setIsRemoving] = useState(false);
  const labels = strings.tools.mcp;
  const badge = serverBadge(server);
  const changed = changedTools(server);
  const isEnabled = server.status === "enabled";
  const isOff = server.status === "disabled";
  // 쓰는 중인 서버에 새로 생긴 도구만 따로 알립니다. 검토 전인 서버는 모든 도구가 검토 전입니다.
  const added = isEnabled ? unreviewedTools(server) : [];
  const needsReview = server.status === "review_needed";

  const summary = [
    server.usesNetwork ? labels.network.yes : labels.network.no,
    t("tools.mcp.toolCount", { count: server.tools.length }),
    labels.usage[server.status],
  ].join(" · ");
  const review = (): void => actions.onReview(server.id);
  const cardClass = needsReview ? `${styles.card} ${styles.cardAttention}` : styles.card;

  return (
    <li className={cardClass}>
      <div className={styles.header}>
        <h4 className={styles.name}>{server.name}</h4>
        <span className={`${styles.badge} ${BADGE_STYLES[badge]}`}>{labels.badges[badge]}</span>
      </div>
      <p className={styles.summary}>{summary}</p>

      {badge === "failed" && (
        <p className={styles.reason}>
          {labels.failedReason}
          <span className={styles.reasonText}>{server.lastError}</span>
        </p>
      )}
      {changed.length > 0 && (
        <AttentionRow
          label={t("tools.mcp.changed", { count: changed.length })}
          tools={changed}
          buttonLabel={labels.actions.reviewAgain}
          isBusy={isBusy}
          onReview={review}
        />
      )}
      {added.length > 0 && (
        <AttentionRow
          label={t("tools.mcp.unreviewed", { count: added.length })}
          tools={added}
          buttonLabel={labels.actions.review}
          isBusy={isBusy}
          onReview={review}
        />
      )}

      {isRemoving && (
        <div className={styles.confirm} role="group" aria-label={labels.actions.remove}>
          <p className={styles.confirmText}>{t("tools.mcp.removeQuestion", { name: server.name })}</p>
          <div className={styles.actions}>
            <button
              type="button"
              className={styles.button}
              disabled={isBusy}
              onClick={() => actions.onRemove(server.id)}
            >
              {labels.actions.confirmRemove}
            </button>
            <button type="button" className={styles.quietButton} onClick={() => setIsRemoving(false)}>
              {labels.actions.cancel}
            </button>
          </div>
        </div>
      )}
      {!isRemoving && (
        <div className={styles.actions}>
          {!isOff && (
            <button
              type="button"
              className={needsReview ? styles.primaryButton : styles.button}
              disabled={isBusy}
              onClick={review}
            >
              {labels.actions.review}
            </button>
          )}
          <button
            type="button"
            className={styles.quietButton}
            disabled={isBusy}
            onClick={() => actions.onSetEnabled(server.id, isOff)}
          >
            {isOff ? labels.actions.turnOn : labels.actions.turnOff}
          </button>
          {!isOff && (
            <button
              type="button"
              className={styles.quietButton}
              disabled={isBusy}
              onClick={() => actions.onInspect(server.id)}
            >
              {labels.actions.inspect}
            </button>
          )}
          <button
            type="button"
            className={styles.quietButton}
            disabled={isBusy}
            onClick={() => setIsRemoving(true)}
          >
            {labels.actions.remove}
          </button>
        </div>
      )}
    </li>
  );
}
