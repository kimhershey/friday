/**
 * @file useExportBundles.ts
 * @description 학습 데이터 창의 내보내기 탭이 쓰는 묶음의 목록을 가져오고, 묶음을 만들고 멈추고 지우는 훅입니다.
 * @module features/feedback/hooks/useExportBundles
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { withBundle } from "@/features/feedback/lib/bundleView";
import {
  requestBundleCancel,
  requestBundleCreate,
  requestBundleDelete,
  requestBundles,
} from "@/features/feedback/services/exportClient";
import type { BundleBoard } from "@/features/feedback/types/export";

/** 만드는 중인 묶음이 있을 때 진행을 다시 묻는 간격(ms). */
const BUILDING_POLL_MS = 1500;

export type ExportBundlesView = {
  /** 묶음의 목록. 첫 답이 오기 전에는 null */
  board: BundleBoard | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 새 묶음을 만들어 달라고 합니다. */
  create: () => Promise<void>;
  /** 만드는 중인 묶음을 멈춥니다. */
  cancel: (exportId: string) => Promise<void>;
  /** 묶음을 지웁니다. */
  remove: (exportId: string) => Promise<void>;
};

/**
 * 묶음의 목록과 그것을 바꾸는 동작을 돌려줍니다. 만드는 중인 묶음이 있는 동안에만 진행을 다시 묻습니다.
 * @returns {ExportBundlesView} 목록, 상태, 동작
 */
export function useExportBundles(): ExportBundlesView {
  const [board, setBoard] = useState<BundleBoard | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const isBuilding = board?.isBuilding ?? false;

  const refresh = useCallback(async (): Promise<void> => {
    const result = await requestBundles();
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setBoard(result.value);
  }, []);

  // 탭이 열릴 때 목록을 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      await refresh();
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [refresh]);

  // 만드는 중인 묶음이 있는 동안에만 진행을 다시 묻습니다.
  useEffect(() => {
    if (!isBuilding) {
      return;
    }
    const timer = window.setInterval(() => void refresh(), BUILDING_POLL_MS);
    return () => {
      window.clearInterval(timer);
    };
  }, [isBuilding, refresh]);

  const create = useCallback(async (): Promise<void> => {
    const result = await requestBundleCreate();
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      await refresh();
      return;
    }
    setNoticeCode(null);
    setBoard((current) => (current === null ? current : withBundle(current, result.value)));
  }, [refresh]);

  const cancel = useCallback(
    async (exportId: string): Promise<void> => {
      const result = await requestBundleCancel(exportId);
      if (!isMountedRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        await refresh();
        return;
      }
      setNoticeCode(null);
      setBoard((current) => (current === null ? current : withBundle(current, result.value)));
    },
    [refresh],
  );

  const remove = useCallback(
    async (exportId: string): Promise<void> => {
      const result = await requestBundleDelete(exportId);
      if (!isMountedRef.current) {
        return;
      }
      setNoticeCode(result.ok ? null : result.code);
      await refresh();
    },
    [refresh],
  );

  return { board, noticeCode, create, cancel, remove };
}
