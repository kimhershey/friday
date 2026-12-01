/**
 * @file useResolvedApprovals.ts
 * @description 지난 결정(끝난 승인 요청)을 가져와 최신으로 유지하는 훅입니다.
 * @module features/approval/hooks/useResolvedApprovals
 */

"use client";

import { useEffect, useState } from "react";

import { requestResolvedApprovals } from "@/features/approval/services/approvalClient";
import type { ResolvedApproval } from "@/features/approval/types/approval";

/** 탭이 열려 있는 동안 다시 묻는 간격(ms). */
const REFRESH_MS = 5000;

export type ResolvedApprovalsView = {
  /** 지난 결정(새것부터). 첫 답이 오기 전에는 null */
  items: ResolvedApproval[] | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
};

/**
 * 지난 결정을 가져오고, 쓰는 동안 주기적으로 다시 묻습니다.
 * @returns {ResolvedApprovalsView} 목록과 오류 코드
 */
export function useResolvedApprovals(): ResolvedApprovalsView {
  const [items, setItems] = useState<ResolvedApproval[] | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);

  useEffect(() => {
    let isCurrent = true;
    const load = async (): Promise<void> => {
      const result = await requestResolvedApprovals();
      // 탭을 떠난 뒤에 온 답은 버립니다.
      if (!isCurrent) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      setItems(result.value);
    };
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      isCurrent = false;
      window.clearInterval(timer);
    };
  }, []);

  return { items, noticeCode };
}
