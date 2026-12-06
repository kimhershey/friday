/**
 * @file useNotices.ts
 * @description 지금 울리는 알람과 알림, 닫지 않은 결과, 음성을 만들지 못한다는 알림을 최신으로 유지하고, 화면의 단추로 끄거나 미루거나 닫는 훅입니다.
 * @module features/notice/hooks/useNotices
 *
 * 목록은 상태 스트림이 알려 줍니다. 스트림을 여는 쪽이 `receiveRinging`, `receiveResults`, `receiveSpeechOutput`에
 * 사건의 내용을 넘깁니다.
 */

"use client";

import { useCallback, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import { parseResults, parseRinging, parseSpeechOutput } from "@/features/notice/lib/noticeParse";
import {
  requestAlarmDismiss,
  requestAlarmSnooze,
  requestResultDismiss,
} from "@/features/notice/services/noticeClient";
import { SNOOZE_MINUTES, type ResultItem, type RingingItem } from "@/features/notice/types/notice";

/** 이미 말로 끄거나 미룬 것을 화면에서 또 눌렀을 때의 오류 코드. 목록이 곧 바뀌므로 알리지 않습니다. */
const ALREADY_ANSWERED_CODE = "alarm_not_ringing";

const NO_RINGING: readonly RingingItem[] = [];
const NO_RESULTS: readonly ResultItem[] = [];

export type NoticesView = {
  /** 지금 울리는 알람과 알림(먼저 울리기 시작한 것부터) */
  ringing: readonly RingingItem[];
  /** 닫지 않은 결과(새로 끝난 것부터) */
  results: readonly ResultItem[];
  /** 음성을 만들지 못하고 있는지(VR-18). 다시 만들 수 있게 되면 false */
  isSpeechFailing: boolean;
  /** 단추의 요청을 보내고 있는 항목의 번호. 없으면 null */
  busyId: string | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 상태 스트림의 alarms 사건 내용을 받습니다. */
  receiveRinging: (data: unknown) => void;
  /** 상태 스트림의 schedule_results 사건 내용을 받습니다. */
  receiveResults: (data: unknown) => void;
  /** 상태 스트림의 speech_output 사건 내용을 받습니다. */
  receiveSpeechOutput: (data: unknown) => void;
  /** 스트림이 끊겼을 때 부릅니다. 목록을 비웁니다. */
  reset: () => void;
  /** 울리는 알람이나 알림 하나를 끕니다. */
  dismiss: (runId: string) => Promise<void>;
  /** 울리는 알람이나 알림 하나를 5분 뒤로 미룹니다. */
  snooze: (runId: string) => Promise<void>;
  /** 결과 카드 하나를 닫습니다. */
  closeResult: (runId: string) => Promise<void>;
};

/**
 * 알림 판에 보일 목록과 단추의 동작을 돌려줍니다.
 * @returns {NoticesView} 목록, 상태, 동작
 */
export function useNotices(): NoticesView {
  const [ringing, setRinging] = useState<readonly RingingItem[]>(NO_RINGING);
  const [results, setResults] = useState<readonly ResultItem[]>(NO_RESULTS);
  const [isSpeechFailing, setIsSpeechFailing] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);

  const receiveRinging = useCallback((data: unknown): void => {
    const parsed = parseRinging(data);
    if (parsed === null) {
      return;
    }
    setRinging(parsed);
    // 목록이 바뀌었으면 앞선 오류 알림은 지난 일입니다.
    setNoticeCode(null);
  }, []);

  const receiveResults = useCallback((data: unknown): void => {
    const parsed = parseResults(data);
    if (parsed === null) {
      return;
    }
    setResults(parsed);
  }, []);

  const receiveSpeechOutput = useCallback((data: unknown): void => {
    const parsed = parseSpeechOutput(data);
    if (parsed === null) {
      return;
    }
    setIsSpeechFailing(parsed);
  }, []);

  const reset = useCallback((): void => {
    setRinging(NO_RINGING);
    setResults(NO_RESULTS);
    setIsSpeechFailing(false);
  }, []);

  /** 단추의 요청 하나를 보내고, 보내는 동안 그 항목의 단추를 막습니다. */
  const send = useCallback(
    async (runId: string, request: () => Promise<ApiResult<null>>): Promise<void> => {
      setBusyId(runId);
      setNoticeCode(null);
      const result = await request();
      setBusyId(null);
      if (result.ok || result.code === ALREADY_ANSWERED_CODE) {
        return;
      }
      setNoticeCode(result.code);
    },
    [],
  );

  const dismiss = useCallback(
    (runId: string): Promise<void> => send(runId, () => requestAlarmDismiss(runId)),
    [send],
  );
  const snooze = useCallback(
    (runId: string): Promise<void> => send(runId, () => requestAlarmSnooze(runId, SNOOZE_MINUTES)),
    [send],
  );
  const closeResult = useCallback(
    (runId: string): Promise<void> => send(runId, () => requestResultDismiss(runId)),
    [send],
  );

  return {
    ringing,
    results,
    isSpeechFailing,
    busyId,
    noticeCode,
    receiveRinging,
    receiveResults,
    receiveSpeechOutput,
    reset,
    dismiss,
    snooze,
    closeResult,
  };
}
