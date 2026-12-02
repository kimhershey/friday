/**
 * @file useTools.ts
 * @description 등록된 내장 도구의 목록을 가져오는 훅입니다. 목록은 백엔드가 켜질 때 정해지므로 창을 열 때 한 번 묻습니다.
 * @module features/tools/hooks/useTools
 */

"use client";

import { useEffect, useState } from "react";

import { requestTools } from "@/features/tools/services/toolClient";
import type { BuiltinTool } from "@/features/tools/types/tool";

export type ToolsView = {
  /** 등록된 도구. 답이 오기 전에는 null */
  tools: BuiltinTool[] | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
};

/**
 * 도구의 목록을 한 번 가져옵니다.
 * @returns {ToolsView} 목록과 오류 코드
 */
export function useTools(): ToolsView {
  const [tools, setTools] = useState<BuiltinTool[] | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);

  useEffect(() => {
    let isCurrent = true;
    const load = async (): Promise<void> => {
      const result = await requestTools();
      // 창을 닫은 뒤에 온 답은 버립니다.
      if (!isCurrent) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      setTools(result.value);
    };
    void load();
    return () => {
      isCurrent = false;
    };
  }, []);

  return { tools, noticeCode };
}
