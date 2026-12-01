/**
 * @file useModels.ts
 * @description 모델 등록부를 가져오고, 가져오는 중인 모델이 있으면 진행을 다시 물어 최신으로 유지하는 훅입니다.
 * @module features/models/hooks/useModels
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { isImporting } from "@/features/models/lib/modelsView";
import {
  requestModelAction,
  requestModelDelete,
  requestModels,
} from "@/features/models/services/modelsClient";
import type { ModelAction, ModelItem, ModelsResult } from "@/features/models/types/models";

/** 가져오는 중인 모델이 있을 때 진행을 다시 묻는 간격(ms). */
const IMPORT_REFRESH_MS = 2000;

export type ModelsView = {
  models: ModelItem[];
  /** 첫 답을 기다리는 중인지 */
  isLoading: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 등록부를 다시 가져옵니다. */
  refresh: () => Promise<void>;
  /** 모델에 동작(가져오기 취소, 보관, 되살리기)을 하고 등록부를 다시 가져옵니다. */
  runAction: (modelId: string, action: ModelAction) => Promise<void>;
  /** 모델을 지우고 등록부를 다시 가져옵니다. */
  remove: (modelId: string) => Promise<void>;
};

/**
 * 모델 등록부와 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {ModelsView} 모델 목록, 상태, 동작
 */
export function useModels(): ModelsView {
  const [models, setModels] = useState<ModelItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 받은 등록부를 상태에 반영합니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const apply = useCallback((result: ModelsResult<ModelItem[]>): void => {
    if (!isMountedRef.current) {
      return;
    }
    setIsLoading(false);
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setModels(result.value);
  }, []);

  const refresh = useCallback(async (): Promise<void> => {
    apply(await requestModels());
  }, [apply]);

  // 처음 열릴 때 한 번 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      apply(await requestModels());
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [apply]);

  // 가져오는 중인 모델이 있는 동안에만 진행을 다시 묻습니다.
  const hasImporting = models.some(isImporting);
  useEffect(() => {
    if (!hasImporting) {
      return;
    }
    const timer = window.setInterval(() => void refresh(), IMPORT_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [hasImporting, refresh]);

  const runAction = useCallback(
    async (modelId: string, action: ModelAction): Promise<void> => {
      const result = await requestModelAction(modelId, action);
      setNoticeCode(result.ok ? null : result.code);
      await refresh();
    },
    [refresh],
  );

  const remove = useCallback(
    async (modelId: string): Promise<void> => {
      const result = await requestModelDelete(modelId);
      setNoticeCode(result.ok ? null : result.code);
      await refresh();
    },
    [refresh],
  );

  return { models, isLoading, noticeCode, refresh, runAction, remove };
}
