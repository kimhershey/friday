/**
 * @file McpServersTab.tsx
 * @description 도구 창(FW-06)의 MCP 서버 탭 — 서버의 목록, 서버를 더하는 칸, 검토 화면을 오갑니다(시안 WTools의 MCP 서버 탭).
 * @module features/mcp/components/mcp-servers-tab/McpServersTab
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { McpReview } from "@/features/mcp/components/mcp-review/McpReview";
import {
  McpServerCard,
  type McpServerCardActions,
} from "@/features/mcp/components/mcp-server-card/McpServerCard";
import { McpServerForm } from "@/features/mcp/components/mcp-server-form/McpServerForm";
import type { McpServersView } from "@/features/mcp/hooks/useMcpServers";
import type { McpReviewItem, McpServerDraft } from "@/features/mcp/types/mcp";
import { useLocale } from "@/i18n/useLocale";

import styles from "./McpServersTab.module.css";

/** 탭 안에서 보고 있는 화면: 목록, 서버 더하기, 서버 하나의 검토. */
type Screen =
  | { kind: "list" }
  | { kind: "add" }
  | { kind: "review"; serverId: string };

const LIST_SCREEN: Screen = { kind: "list" };

type McpServersTabProps = {
  /** 서버의 목록과 그것을 바꾸는 동작 */
  view: McpServersView;
};

/**
 * MCP 서버 탭의 내용을 그립니다.
 * @param {McpServersTabProps} props - 서버의 목록과 동작
 * @returns {ReactNode} 목록, 더하는 칸, 검토 화면 가운데 하나와 알림
 */
export function McpServersTab({ view }: McpServersTabProps): ReactNode {
  const { strings } = useLocale();
  const [screen, setScreen] = useState<Screen>(LIST_SCREEN);
  const labels = strings.tools.mcp;
  const { servers } = view;

  /** 화면을 옮기면서 지난 알림을 지웁니다. */
  const show = (next: Screen): void => {
    view.clearNotice();
    setScreen(next);
  };
  /** 서버를 등록하고, 되면 바로 그 서버의 검토 화면으로 갑니다. */
  const add = async (draft: McpServerDraft): Promise<boolean> => {
    const serverId = await view.add(draft);
    if (serverId === null) {
      return false;
    }
    setScreen({ kind: "review", serverId });
    return true;
  };
  const cardActions: McpServerCardActions = {
    onReview: (serverId) => show({ kind: "review", serverId }),
    onSetEnabled: (serverId, enabled) => void view.setEnabled(serverId, enabled),
    onInspect: (serverId) => void view.inspect(serverId),
    onRemove: (serverId) => void view.remove(serverId),
  };

  const notice = view.noticeCode !== null && (
    <p className={styles.notice} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );

  if (screen.kind === "add") {
    return (
      <div>
        <McpServerForm isBusy={view.isBusy} onSubmit={add} onCancel={() => show(LIST_SCREEN)} />
        {notice}
      </div>
    );
  }

  // 검토하던 서버가 그사이 지워졌으면 목록을 보입니다.
  const reviewed =
    screen.kind === "review" ? servers?.find((server) => server.id === screen.serverId) : undefined;
  if (reviewed !== undefined) {
    const serverId = reviewed.id;
    return (
      <div>
        <McpReview
          key={serverId}
          server={reviewed}
          isBusy={view.isBusy}
          onSave={(tools: McpReviewItem[]) => view.review(serverId, tools)}
          onSetUsesNetwork={(usesNetwork) => void view.setUsesNetwork(serverId, usesNetwork)}
          onBack={() => show(LIST_SCREEN)}
        />
        {notice}
      </div>
    );
  }

  return (
    <div>
      {servers === null && view.noticeCode === null && <p className={styles.muted}>{labels.loading}</p>}
      {servers !== null && servers.length === 0 && <p className={styles.muted}>{labels.empty}</p>}
      {servers !== null && servers.length > 0 && (
        <ul className={styles.list} aria-label={labels.listLabel}>
          {servers.map((server) => (
            <McpServerCard
              key={server.id}
              server={server}
              isBusy={view.isBusy}
              actions={cardActions}
            />
          ))}
        </ul>
      )}
      {notice}
      <div className={styles.actions}>
        <button type="button" className={styles.button} onClick={() => show({ kind: "add" })}>
          {labels.actions.add}
        </button>
      </div>
      <p className={styles.note}>{labels.note}</p>
    </div>
  );
}
