/**
 * @file useApprovals.ts
 * @description 대답을 기다리는 승인 요청을 최신으로 유지하고, 화면에서 승인이나 거부로 답하는 훅입니다.
 * @module features/approval/hooks/useApprovals
 *
 * 목록은 상태 스트림이 알려 줍니다. 스트림을 여는 쪽이 `receive`에 사건의 내용을 넘깁니다.
 */

"use client";

import { useCallback, useEffect, useState } from "react";

import { parsePendingApprovals } from "@/features/approval/lib/approvalParse";
import { requestApprovalDecision } from "@/features/approval/services/approvalClient";
import {
  NO_PENDING_APPROVALS,
  type ApprovalDecision,
  type PendingApprovals,
} from "@/features/approval/types/approval";

/** 남은 시간을 다시 세는 간격(ms). */
const TICK_MS = 500;

export type ApprovalsView = {
  /** 대답을 기다리는 요청과 서버와의 시계 차이 */
  pending: PendingApprovals;
  /** 지금 이 화면의 시각(ms). 남은 시간을 셀 때 씁니다. */
  nowMs: number;
  /** 답을 보내고 있는 요청의 번호. 없으면 null */
  busyId: string | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 상태 스트림의 approvals 사건 내용을 받습니다. */
  receive: (data: unknown) => void;
  /** 스트림이 끊겼을 때 부릅니다. 목록을 비웁니다. */
  reset: () => void;
  /** 요청에 승인이나 거부로 답합니다. */
  decide: (approvalId: string, decision: ApprovalDecision) => Promise<void>;
};

/**
 * 대답을 기다리는 승인 요청과 그것에 답하는 동작을 돌려줍니다.
 * @returns {ApprovalsView} 목록, 지금 시각, 상태, 동작
 */
export function useApprovals(): ApprovalsView {
  const [pending, setPending] = useState<PendingApprovals>(NO_PENDING_APPROVALS);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [busyId, setBusyId] = useState<string | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const hasPending = pending.items.length > 0;

  // 기다리는 요청이 있는 동안에만 시각을 다시 읽어 남은 시간을 줄입니다.
  useEffect(() => {
    if (!hasPending) {
      return;
    }
    const timer = window.setInterval(() => setNowMs(Date.now()), TICK_MS);
    return () => window.clearInterval(timer);
  }, [hasPending]);

  const receive = useCallback((data: unknown): void => {
    const receivedAtMs = Date.now();
    const parsed = parsePendingApprovals(data, receivedAtMs);
    if (parsed === null) {
      return;
    }
    setNowMs(receivedAtMs);
    setPending(parsed);
    // 목록이 바뀌었으면 앞선 오류 알림은 지난 일입니다.
    setNoticeCode(null);
  }, []);

  const reset = useCallback((): void => {
    setPending(NO_PENDING_APPROVALS);
  }, []);

  const decide = useCallback(
    async (approvalId: string, decision: ApprovalDecision): Promise<void> => {
      setBusyId(approvalId);
      setNoticeCode(null);
      const result = await requestApprovalDecision(approvalId, decision);
      setBusyId(null);
      if (!result.ok) {
        setNoticeCode(result.code);
      }
    },
    [],
  );

  return { pending, nowMs, busyId, noticeCode, receive, reset, decide };
}
