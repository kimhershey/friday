/**
 * @file useWindowPositions.ts
 * @description 떠 있는 창을 옮긴 자리를 창마다 기억하고, 처음 자리로 되돌리는 훅입니다(UI-17).
 * @module features/hud/hooks/useWindowPositions
 */

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { WindowPosition } from "@/common/hooks/useWindowDrag";
import { toStoredPosition, toWindowName } from "@/features/hud/lib/windowPositions";
import {
  requestResetWindowPositions,
  requestSaveWindowPosition,
  requestWindowPositions,
} from "@/features/hud/services/windowPositionsClient";
import type {
  FloatingWindowId,
  WindowPlacement,
  WindowPlacesControl,
  WindowPositions,
} from "@/features/hud/types/windowPositions";

export type WindowPlaces = {
  /**
   * 창 하나에 넘길 자리와 동작을 만듭니다.
   * @param {FloatingWindowId} windowId - 창의 이름
   * @returns {WindowPlacement} 기억해 둔 자리와, 옮긴 자리를 기억하는 동작
   */
  placementOf: (windowId: FloatingWindowId) => WindowPlacement;
  /** 설정 창에 넘길, 처음 자리로 되돌리는 동작 */
  control: WindowPlacesControl;
};

/**
 * 창마다 기억해 둔 자리와 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {WindowPlaces} 창에 넘길 자리, 설정 창에 넘길 동작
 */
export function useWindowPositions(): WindowPlaces {
  const [positions, setPositions] = useState<WindowPositions>({});
  const [isResetting, setIsResetting] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  // 가져오는 사이에 창을 옮겼으면, 늦게 온 답이 그 자리를 덮지 않게 합니다.
  const hasChangedRef = useRef(false);

  // 주 화면이 뜰 때 한 번 가져옵니다. 가져오지 못하면 창은 처음 자리에 뜹니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestWindowPositions();
      if (isMountedRef.current && result.ok && !hasChangedRef.current) {
        setPositions(result.value);
      }
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const settle = useCallback((windowId: FloatingWindowId, position: WindowPosition): void => {
    const windowName = toWindowName(windowId);
    if (windowName === null) {
      return;
    }
    // 화면에는 바로 입히고, 기억은 뒤에서 시킵니다. 기억하지 못해도 창은 그 자리에 둡니다.
    const stored = toStoredPosition(position);
    hasChangedRef.current = true;
    setPositions((current) => ({ ...current, [windowId]: stored }));
    void requestSaveWindowPosition(windowName, stored);
  }, []);

  const reset = useCallback((): void => {
    const run = async (): Promise<void> => {
      setIsResetting(true);
      const result = await requestResetWindowPositions();
      if (!isMountedRef.current) {
        return;
      }
      setIsResetting(false);
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      hasChangedRef.current = true;
      setNoticeCode(null);
      setPositions(result.value);
    };
    void run();
  }, []);

  const placementOf = useCallback(
    (windowId: FloatingWindowId): WindowPlacement => ({
      saved: positions[windowId] ?? null,
      onSettle: (position) => settle(windowId, position),
    }),
    [positions, settle],
  );

  const control = useMemo<WindowPlacesControl>(
    () => ({
      hasMoved: Object.keys(positions).length > 0,
      isResetting,
      noticeCode,
      reset,
    }),
    [positions, isResetting, noticeCode, reset],
  );

  return { placementOf, control };
}
