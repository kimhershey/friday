/**
 * @file useModelImport.ts
 * @description 이 PC의 모델 파일을 올려 가져오기를 시작하는 훅 — 표를 받고, 파일을 올리고, 올린 양을 알립니다.
 * @module features/models/hooks/useModelImport
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { requestUploadTicket, uploadModelFile } from "@/features/models/services/modelsClient";
import type { ImportRequest } from "@/features/models/types/models";

export type ImportPhase = "idle" | "requesting" | "uploading";

export type ModelImportView = {
  phase: ImportPhase;
  /** 올린 양(0~100) */
  percent: number;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /**
   * 가져오기를 시작합니다.
   * @returns 파일을 다 올렸으면 true
   */
  start: (request: ImportRequest) => Promise<boolean>;
  /** 올리는 중이면 멈춥니다. */
  cancel: () => void;
};

/**
 * 모델 파일 올리기의 상태와 동작을 돌려줍니다.
 * @param {() => Promise<void>} onChanged - 등록부가 바뀌었을 때 부르는 함수(목록을 다시 가져옵니다)
 * @returns {ModelImportView} 상태와 동작
 */
export function useModelImport(onChanged: () => Promise<void>): ModelImportView {
  const [phase, setPhase] = useState<ImportPhase>("idle");
  const [percent, setPercent] = useState(0);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // 창을 닫으면 올리던 것을 멈춥니다. 받다 만 파일은 백엔드가 버립니다.
  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  const start = useCallback(
    async (request: ImportRequest): Promise<boolean> => {
      setNoticeCode(null);
      setPercent(0);

      // 1) 모델을 등록하고 올리기 표를 받습니다.
      setPhase("requesting");
      const ticket = await requestUploadTicket(request);
      if (!ticket.ok) {
        setPhase("idle");
        setNoticeCode(ticket.code);
        return false;
      }
      await onChanged();

      // 2) 표로 파일을 올립니다. 표는 이 함수 안에서만 쓰고 저장하지 않습니다.
      const abortController = new AbortController();
      abortRef.current = abortController;
      setPhase("uploading");
      const uploaded = await uploadModelFile(ticket.value, request.file, setPercent, abortController.signal);
      abortRef.current = null;
      setPhase("idle");
      await onChanged();

      if (!uploaded.ok) {
        // 직접 멈춘 경우는 오류로 알리지 않습니다.
        setNoticeCode(abortController.signal.aborted ? null : uploaded.code);
        return false;
      }
      return true;
    },
    [onChanged],
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  return { phase, percent, noticeCode, start, cancel };
}
