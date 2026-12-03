/**
 * @file useMcpServers.ts
 * @description MCP 서버의 목록을 가져오고, 더하기·검토·켜고 끄기·다시 조회·지우기를 한 뒤 최신으로 맞추는 훅입니다.
 * @module features/mcp/hooks/useMcpServers
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestMcpServerAdd,
  requestMcpServerEnabled,
  requestMcpServerInspect,
  requestMcpServerNetwork,
  requestMcpServerRemove,
  requestMcpServerReview,
  requestMcpServers,
} from "@/features/mcp/services/mcpClient";
import type { McpReviewItem, McpServer, McpServerDraft } from "@/features/mcp/types/mcp";

/** 창이 열려 있는 동안 목록을 다시 묻는 간격(ms). 부르다 막힌 도구와 연결 상태가 보이게 합니다. */
const REFRESH_MS = 5000;

export type McpServersView = {
  /** 등록한 서버. 첫 답이 오기 전에는 null */
  servers: McpServer[] | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 요청을 보내고 답을 기다리는 중인지 */
  isBusy: boolean;
  /** 서버를 등록합니다. 등록했으면 그 서버의 번호, 못 했으면 null */
  add: (draft: McpServerDraft) => Promise<string | null>;
  /** 검토를 마칩니다. 반영했으면 true */
  review: (serverId: string, tools: McpReviewItem[]) => Promise<boolean>;
  /** 서버를 켜거나 끕니다. */
  setEnabled: (serverId: string, enabled: boolean) => Promise<void>;
  /** PC 밖 통신 표시를 바꿉니다. */
  setUsesNetwork: (serverId: string, usesNetwork: boolean) => Promise<void>;
  /** 서버의 도구 목록을 다시 조회합니다. */
  inspect: (serverId: string) => Promise<void>;
  /** 서버를 지웁니다. */
  remove: (serverId: string) => Promise<void>;
  /** 알림을 지웁니다. */
  clearNotice: () => void;
};

/**
 * MCP 서버의 목록과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {McpServersView} 목록, 상태, 동작
 */
export function useMcpServers(): McpServersView {
  const [servers, setServers] = useState<McpServer[] | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const [isBusy, setIsBusy] = useState(false);
  const isMountedRef = useRef(true);

  /** 목록을 다시 가져옵니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const refresh = useCallback(async (): Promise<void> => {
    const result = await requestMcpServers();
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setServers(result.value);
  }, []);

  // 처음 열릴 때 가져오고, 열려 있는 동안 다시 묻습니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      await refresh();
    };
    void load();
    const timer = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [refresh]);

  /** 목록을 바꾸는 요청을 보내고, 결과를 알린 뒤 목록을 다시 가져옵니다. */
  const runChange = useCallback(
    async <T>(request: () => Promise<ApiResult<T>>): Promise<ApiResult<T>> => {
      setIsBusy(true);
      const result = await request();
      if (isMountedRef.current) {
        setNoticeCode(result.ok ? null : result.code);
      }
      await refresh();
      if (isMountedRef.current) {
        setIsBusy(false);
      }
      return result;
    },
    [refresh],
  );

  const add = useCallback(
    async (draft: McpServerDraft): Promise<string | null> => {
      const result = await runChange(() => requestMcpServerAdd(draft));
      return result.ok ? result.value.id : null;
    },
    [runChange],
  );

  const review = useCallback(
    async (serverId: string, tools: McpReviewItem[]): Promise<boolean> => {
      const result = await runChange(() => requestMcpServerReview(serverId, tools));
      return result.ok;
    },
    [runChange],
  );

  const setEnabled = useCallback(
    async (serverId: string, enabled: boolean): Promise<void> => {
      await runChange(() => requestMcpServerEnabled(serverId, enabled));
    },
    [runChange],
  );

  const setUsesNetwork = useCallback(
    async (serverId: string, usesNetwork: boolean): Promise<void> => {
      await runChange(() => requestMcpServerNetwork(serverId, usesNetwork));
    },
    [runChange],
  );

  const inspect = useCallback(
    async (serverId: string): Promise<void> => {
      await runChange(() => requestMcpServerInspect(serverId));
    },
    [runChange],
  );

  const remove = useCallback(
    async (serverId: string): Promise<void> => {
      await runChange(() => requestMcpServerRemove(serverId));
    },
    [runChange],
  );

  const clearNotice = useCallback((): void => setNoticeCode(null), []);

  return {
    servers,
    noticeCode,
    isBusy,
    add,
    review,
    setEnabled,
    setUsesNetwork,
    inspect,
    remove,
    clearNotice,
  };
}
