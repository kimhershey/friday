/**
 * @file useModelEvals.ts
 * @description 모델 창의 "학습 결과물" 탭이 쓰는 평가와 판정을 가져오고, 평가, 교체, 되돌리기를 하는 훅입니다.
 * @module features/models/hooks/useModelEvals
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestEvalAction,
  requestEvalBoard,
  requestRollback,
} from "@/features/models/services/evalsClient";
import type { EvalAction, EvalBoard } from "@/features/models/types/evals";
import type { ModelsResult } from "@/features/models/types/models";

/** 돌리는 중인 평가가 있을 때 진행을 다시 묻는 간격(ms). */
const RUNNING_POLL_MS = 2000;

/** 되돌리기를 하는 동안 바쁜 표시에 쓰는 이름. 모델 번호와 겹치지 않습니다. */
export const ROLLBACK_BUSY_ID = "rollback";

/** 교체했다는 안내의 코드. 오류 코드와 같은 자리에 보여 줍니다. */
export const REPLACED_NOTICE_CODE = "replaced";
/** 되돌렸다는 안내의 코드. */
export const ROLLED_BACK_NOTICE_CODE = "rolled_back";

export type EvalNotice = {
  code: string;
  /** 잘 끝났다는 안내인지(오류가 아닌지) */
  isDone: boolean;
};

export type ModelEvalsView = {
  /** 탭의 전체 값. 첫 답이 오기 전에는 null */
  board: EvalBoard | null;
  notice: EvalNotice | null;
  /** 지금 동작을 처리하는 중인 모델의 번호(되돌리기는 ROLLBACK_BUSY_ID). 없으면 null */
  busyId: string | null;
  /** 학습 결과물에 동작(평가 시작, 평가 멈춤, 교체)을 합니다. */
  run: (modelId: string, action: EvalAction) => Promise<void>;
  /** 대화 모델을 이전 것으로 되돌립니다. */
  rollback: () => Promise<void>;
};

/**
 * 평가와 판정, 그것을 바꾸는 동작을 돌려줍니다. 돌리는 중인 평가가 있는 동안에만 진행을 다시 묻습니다.
 * @param {() => Promise<void>} onSlotsChanged - 자리의 모델이 바뀌었을 때 부르는 함수(등록부를 다시 가져옵니다)
 * @returns {ModelEvalsView} 전체 값, 상태, 동작
 */
export function useModelEvals(onSlotsChanged: () => Promise<void>): ModelEvalsView {
  const [board, setBoard] = useState<EvalBoard | null>(null);
  const [notice, setNotice] = useState<EvalNotice | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const isRunning = board?.isRunning ?? false;

  /** 받은 값을 상태에 반영합니다. 실패한 답은 오류 안내로 바꿉니다. */
  const apply = useCallback((result: ModelsResult<EvalBoard>): boolean => {
    if (!isMountedRef.current) {
      return false;
    }
    if (!result.ok) {
      setNotice({ code: result.code, isDone: false });
      return false;
    }
    setBoard(result.value);
    return true;
  }, []);

  const refresh = useCallback(async (): Promise<void> => {
    apply(await requestEvalBoard());
  }, [apply]);

  // 탭이 열릴 때 한 번 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      apply(await requestEvalBoard());
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [apply]);

  // 돌리는 중인 평가가 있는 동안에만 진행을 다시 묻습니다.
  useEffect(() => {
    if (!isRunning) {
      return;
    }
    const timer = window.setInterval(() => void refresh(), RUNNING_POLL_MS);
    return () => window.clearInterval(timer);
  }, [isRunning, refresh]);

  const run = useCallback(
    async (modelId: string, action: EvalAction): Promise<void> => {
      setBusyId(modelId);
      setNotice(null);
      const isApplied = apply(await requestEvalAction(modelId, action));
      if (!isMountedRef.current) {
        return;
      }
      setBusyId(null);

      // 거절된 뒤에는 그 사이에 바뀐 상태를 다시 가져와 보여 줍니다.
      if (!isApplied) {
        await refresh();
        return;
      }
      if (action === "replace") {
        setNotice({ code: REPLACED_NOTICE_CODE, isDone: true });
        await onSlotsChanged();
      }
    },
    [apply, onSlotsChanged, refresh],
  );

  const rollback = useCallback(async (): Promise<void> => {
    setBusyId(ROLLBACK_BUSY_ID);
    setNotice(null);
    const isApplied = apply(await requestRollback());
    if (!isMountedRef.current) {
      return;
    }
    setBusyId(null);
    if (!isApplied) {
      await refresh();
      return;
    }
    setNotice({ code: ROLLED_BACK_NOTICE_CODE, isDone: true });
    await onSlotsChanged();
  }, [apply, onSlotsChanged, refresh]);

  return { board, notice, busyId, run, rollback };
}
