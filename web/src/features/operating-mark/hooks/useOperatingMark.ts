/**
 * @file useOperatingMark.ts
 * @description 프라이데이가 방금 다룬 창을 최신으로 유지하는 훅입니다(UI-16).
 * @module features/operating-mark/hooks/useOperatingMark
 *
 * 값은 상태 스트림이 알려 줍니다. 스트림을 여는 쪽이 `receive`에 사건의 내용을 넘깁니다.
 */

"use client";

import { useCallback, useState } from "react";

import { parseOperatingStatus } from "@/features/operating-mark/lib/operatingMarkParse";
import type { OperatingWindow } from "@/features/operating-mark/types/operatingMark";

export type OperatingMarkView = {
  /** 표시할 창. 없으면 null */
  target: OperatingWindow | null;
  /** 상태 스트림의 operating 사건 내용을 받습니다. */
  receive: (data: unknown) => void;
  /** 스트림이 끊겼을 때 부릅니다. 표시를 지웁니다. */
  reset: () => void;
};

/**
 * 조작 중인 창과, 그것을 받는 함수를 돌려줍니다.
 * @returns {OperatingMarkView} 표시할 창, 받는 함수, 지우는 함수
 */
export function useOperatingMark(): OperatingMarkView {
  const [target, setTarget] = useState<OperatingWindow | null>(null);

  const receive = useCallback((data: unknown): void => {
    const status = parseOperatingStatus(data);
    // 모양이 다른 사건은 버리고, 보이던 것을 그대로 둡니다.
    if (status !== null) {
      setTarget(status.window);
    }
  }, []);

  const reset = useCallback((): void => {
    setTarget(null);
  }, []);

  return { target, receive, reset };
}
