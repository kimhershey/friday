/**
 * @file useExportPreview.ts
 * @description 학습 데이터 창의 내보내기 탭이 쓰는 미리 보기와 가릴 문구를 가져오고, 문구를 더하고 지운 뒤 다시 검사하는 훅입니다.
 * @module features/feedback/hooks/useExportPreview
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestExportPreview,
  requestMaskedPhrases,
  requestMaskedPhrasesSave,
} from "@/features/feedback/services/exportClient";
import type { ExportPreview } from "@/features/feedback/types/export";

export type ExportPreviewView = {
  /** 미리 보기. 첫 답이 오기 전에는 null */
  preview: ExportPreview | null;
  /** 등록한 가릴 문구. 첫 답이 오기 전에는 null */
  phrases: string[] | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 표본이 바뀐 뒤 다시 검사합니다. */
  refresh: () => Promise<void>;
  /** 가릴 문구를 더합니다. 더했으면 true */
  addPhrase: (phrase: string) => Promise<boolean>;
  /** 가릴 문구를 지웁니다. */
  removePhrase: (phrase: string) => Promise<void>;
};

/**
 * 내보내기 전의 미리 보기, 가릴 문구와 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {ExportPreviewView} 미리 보기, 문구, 상태, 동작
 */
export function useExportPreview(): ExportPreviewView {
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [phrases, setPhrases] = useState<string[] | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  const refresh = useCallback(async (): Promise<void> => {
    const result = await requestExportPreview();
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setPreview(result.value);
  }, []);

  // 탭이 열릴 때 미리 보기와 문구를 함께 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const [, phrasesResult] = await Promise.all([refresh(), requestMaskedPhrases()]);
      if (!isMountedRef.current) {
        return;
      }
      if (!phrasesResult.ok) {
        setNoticeCode(phrasesResult.code);
        return;
      }
      setPhrases(phrasesResult.value);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [refresh]);

  /** 문구 목록을 저장하고, 저장했으면 바뀐 문구로 다시 검사합니다. */
  const savePhrases = useCallback(
    async (next: readonly string[]): Promise<boolean> => {
      const result = await requestMaskedPhrasesSave(next);
      if (!isMountedRef.current) {
        return result.ok;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return false;
      }
      setNoticeCode(null);
      setPhrases(result.value);
      await refresh();
      return true;
    },
    [refresh],
  );

  const addPhrase = useCallback(
    (phrase: string): Promise<boolean> => savePhrases([...(phrases ?? []), phrase.trim()]),
    [phrases, savePhrases],
  );

  const removePhrase = useCallback(
    async (phrase: string): Promise<void> => {
      await savePhrases((phrases ?? []).filter((item) => item !== phrase));
    },
    [phrases, savePhrases],
  );

  return { preview, phrases, noticeCode, refresh, addPhrase, removePhrase };
}
