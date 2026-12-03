/**
 * @file ToolsWindowBody.tsx
 * @description 도구 창(FW-06)의 내용 — 내장 도구의 묶음과 등급, MCP 서버의 두 탭을 그립니다(시안 WTools).
 * @module features/tools/components/tools-window/ToolsWindowBody
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { McpServersTab } from "@/features/mcp/components/mcp-servers-tab/McpServersTab";
import { useMcpServers } from "@/features/mcp/hooks/useMcpServers";
import { BuiltinToolTable } from "@/features/tools/components/builtin-tool-table/BuiltinToolTable";
import { useTools } from "@/features/tools/hooks/useTools";
import { groupTools } from "@/features/tools/lib/toolView";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ToolsWindowBody.module.css";

const TABS = ["builtin", "mcp"] as const;

type TabId = (typeof TABS)[number];

type ToolsWindowBodyProps = {
  /** 승인과 권한 창을 엽니다(등급마다 수행하는 방식). */
  onOpenApprovals: () => void;
};

/**
 * 도구 창의 내용을 그립니다.
 * @param {ToolsWindowBodyProps} props - 승인과 권한 창을 여는 함수
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function ToolsWindowBody({ onOpenApprovals }: ToolsWindowBodyProps): ReactNode {
  const { strings, t } = useLocale();
  const { tools, noticeCode } = useTools();
  // 탭의 이름에 서버의 수를 적으므로, 서버의 목록은 창을 열 때부터 가져옵니다.
  const mcpServers = useMcpServers();
  const [activeTab, setActiveTab] = useState<TabId>("builtin");
  const idPrefix = useId();
  const labels = strings.tools.window;
  const notices = strings.tools.notices;
  const panelId = `${idPrefix}-panel`;

  /** 탭의 이름. MCP 서버 탭에는 등록한 서버의 수를 붙입니다. */
  const tabLabel = (tab: TabId): string => {
    if (tab === "mcp") {
      return t("tools.window.tabs.mcp", { count: mcpServers.servers?.length ?? 0 });
    }
    return labels.tabs.builtin;
  };

  return (
    <div>
      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
        {TABS.map((tab) => (
          <button
            key={tab}
            type="button"
            role="tab"
            id={`${idPrefix}-${tab}`}
            aria-selected={activeTab === tab}
            aria-controls={panelId}
            className={activeTab === tab ? `${styles.tab} ${styles.tabActive}` : styles.tab}
            onClick={() => setActiveTab(tab)}
          >
            {tabLabel(tab)}
          </button>
        ))}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`${idPrefix}-${activeTab}`}
        className={styles.panel}
      >
        {activeTab === "builtin" && (
          <>
            <h3 className={styles.heading}>{labels.builtinHeading}</h3>
            {tools === null && noticeCode === null && (
              <p className={styles.muted}>{labels.loading}</p>
            )}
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
          </>
        )}
        {activeTab === "mcp" && <McpServersTab view={mcpServers} />}
      </div>
    </div>
  );
}
