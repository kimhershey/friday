/**
 * @file usePermissionSettings.ts
 * @description 설정 창의 권한 탭이 쓰는 훅 — 권한 설정을 가져오고, 기다리는 시간과 내부 주소를 바꿉니다.
 * @module features/settings/hooks/usePermissionSettings
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import { withHost, withoutHost } from "@/features/settings/lib/permissionSettings";
import {
  requestPermissionSettings,
  requestSaveApprovalWait,
  requestSaveInternalHosts,
} from "@/features/settings/services/permissionSettingsClient";
import type { PermissionSettings } from "@/features/settings/types/permissionSettings";

export type PermissionSettingsView = {
  /** 권한 설정. 아직 받지 못했으면 null */
  settings: PermissionSettings | null;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 승인의 대답을 기다리는 시간을 바꿉니다. */
  changeApprovalWait: (seconds: number) => void;
  /** 내부 주소를 하나 더합니다. 더해졌으면 true */
  addHost: (host: string) => Promise<boolean>;
  /** 내부 주소를 하나 뺍니다. */
  removeHost: (host: string) => void;
};

/**
 * 권한 설정과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {PermissionSettingsView} 설정, 상태, 동작
 */
export function usePermissionSettings(): PermissionSettingsView {
  const [settings, setSettings] = useState<PermissionSettings | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 받은 결과를 화면에 입힙니다. 탭이 닫힌 뒤에 온 답은 버립니다. */
  const accept = useCallback((result: ApiResult<PermissionSettings>): boolean => {
    if (!isMountedRef.current) {
      return false;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return false;
    }
    setNoticeCode(null);
    setSettings(result.value);
    return true;
  }, []);

  // 탭이 열릴 때 한 번 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      accept(await requestPermissionSettings());
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [accept]);

  /** 바꾸는 요청을 보내고 바뀐 설정을 입힙니다. */
  const save = useCallback(
    async (request: () => Promise<ApiResult<PermissionSettings>>): Promise<boolean> => {
      setIsSaving(true);
      const isSaved = accept(await request());
      if (isMountedRef.current) {
        setIsSaving(false);
      }
      return isSaved;
    },
    [accept],
  );

  const changeApprovalWait = useCallback(
    (seconds: number): void => void save(() => requestSaveApprovalWait(seconds)),
    [save],
  );

  const addHost = useCallback(
    async (host: string): Promise<boolean> => {
      if (settings === null) {
        return false;
      }
      return save(() => requestSaveInternalHosts(withHost(settings, host)));
    },
    [save, settings],
  );

  const removeHost = useCallback(
    (host: string): void => {
      if (settings === null) {
        return;
      }
      void save(() => requestSaveInternalHosts(withoutHost(settings, host)));
    },
    [save, settings],
  );

  return { settings, isSaving, noticeCode, changeApprovalWait, addHost, removeHost };
}
