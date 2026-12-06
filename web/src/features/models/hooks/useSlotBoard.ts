/**
 * @file useSlotBoard.ts
 * @description 자리 배정을 가져와 고치고, 고칠 때마다 GPU 메모리 예산을 확인한 뒤 저장하는 훅입니다.
 * @module features/models/hooks/useSlotBoard
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { assignmentsOf, isSameAssignments } from "@/features/models/lib/modelsView";
import {
  requestSlotBoard,
  requestSlotCheck,
  requestSlotSave,
} from "@/features/models/services/modelsClient";
import type {
  ModelsResult,
  OperatingMode,
  SlotAssignments,
  SlotBoard,
} from "@/features/models/types/models";

/** 저장했다는 안내의 코드. 오류 코드와 같은 자리에 보여 줍니다. */
export const SAVED_NOTICE_CODE = "slots_saved";

export type SlotNotice = {
  code: string;
  /** 오류에 딸린 값(예: 예산을 넘는 양) */
  data?: Readonly<Record<string, number | string>>;
};

export type SlotBoardView = {
  /** 지금 고른 조합의 셈. 아직 받지 못했으면 null */
  board: SlotBoard | null;
  /** 지금 고른 조합 */
  assignments: SlotAssignments;
  /** 저장된 배정과 다른지 */
  isDirty: boolean;
  /** 저장하는 중인지 */
  isSaving: boolean;
  notice: SlotNotice | null;
  /** 자리의 모델을 바꾸고 예산을 다시 셈합니다. */
  change: (slotName: string, modelId: string | null) => void;
  save: () => Promise<void>;
  /** 저장된 배정으로 되돌립니다. */
  revert: () => void;
};

/**
 * 실패한 결과를 안내로 바꿉니다.
 * @param {ModelsResult<SlotBoard>} result - 실패한 결과
 * @returns {SlotNotice | null} 안내. 성공한 결과면 null
 */
function noticeOf(result: ModelsResult<SlotBoard>): SlotNotice | null {
  if (result.ok) {
    return null;
  }
  return { code: result.code, data: result.data };
}

/**
 * 운영 모드 하나의 자리 배정과 그것을 고치는 동작을 돌려줍니다.
 * @param {OperatingMode} mode - 운영 모드
 * @returns {SlotBoardView} 자리 배정, 상태, 동작
 */
export function useSlotBoard(mode: OperatingMode): SlotBoardView {
  const [savedBoard, setSavedBoard] = useState<SlotBoard | null>(null);
  const [board, setBoard] = useState<SlotBoard | null>(null);
  const [assignments, setAssignments] = useState<SlotAssignments>({});
  const [isSaving, setIsSaving] = useState(false);
  const [notice, setNotice] = useState<SlotNotice | null>(null);
  // 늦게 온 확인 답이 나중에 고른 조합을 덮지 않게, 마지막 요청의 번호를 기억합니다.
  const checkSequenceRef = useRef(0);

  // 처음 열릴 때와 운영 모드를 바꿀 때 저장된 배정을 가져옵니다.
  useEffect(() => {
    const abortController = new AbortController();

    const load = async (): Promise<void> => {
      const result = await requestSlotBoard(mode, abortController.signal);
      if (abortController.signal.aborted) {
        return;
      }
      if (!result.ok) {
        setNotice(noticeOf(result));
        return;
      }
      setSavedBoard(result.value);
      setBoard(result.value);
      setAssignments(assignmentsOf(result.value));
      // 앞서 보던 모드의 안내는 지웁니다.
      setNotice(null);
    };

    void load();
    return () => abortController.abort();
  }, [mode]);

  const change = useCallback(
    (slotName: string, modelId: string | null) => {
      const next = { ...assignments, [slotName]: modelId };
      setAssignments(next);
      setNotice(null);

      // 고른 조합의 메모리를 저장하지 않고 셈해 보여 줍니다.
      const sequence = checkSequenceRef.current + 1;
      checkSequenceRef.current = sequence;
      const check = async (): Promise<void> => {
        const result = await requestSlotCheck(mode, next);
        if (checkSequenceRef.current !== sequence) {
          return;
        }
        if (!result.ok) {
          setNotice(noticeOf(result));
          return;
        }
        setBoard(result.value);
      };
      void check();
    },
    [assignments, mode],
  );

  const save = useCallback(async (): Promise<void> => {
    setIsSaving(true);
    const result = await requestSlotSave(mode, assignments);
    setIsSaving(false);
    if (!result.ok) {
      setNotice(noticeOf(result));
      return;
    }
    checkSequenceRef.current += 1;
    setSavedBoard(result.value);
    setBoard(result.value);
    setAssignments(assignmentsOf(result.value));
    setNotice({ code: SAVED_NOTICE_CODE });
  }, [assignments, mode]);

  const revert = useCallback(() => {
    if (savedBoard === null) {
      return;
    }
    checkSequenceRef.current += 1;
    setBoard(savedBoard);
    setAssignments(assignmentsOf(savedBoard));
    setNotice(null);
  }, [savedBoard]);

  const isDirty = savedBoard !== null && !isSameAssignments(assignments, assignmentsOf(savedBoard));

  return { board, assignments, isDirty, isSaving, notice, change, save, revert };
}
