/**
 * @file HostedWindowContext.ts
 * @description 지금 그리는 곳이 판마다 따로 띄운 작은 창 안인지를 아래의 컴포넌트에 알립니다(UX-01~03).
 * @module common/components/hosted-frame/HostedWindowContext
 *
 * 떠 있는 창의 틀(FloatingWindow)은 한 화면 안에서는 스스로 자리를 잡고 끌려 다니지만, 따로 띄운 창 안에서는
 * 창 전체를 차지하고 옮기는 일을 창을 띄운 쪽에 맡깁니다.
 */

"use client";

import { createContext, useContext } from "react";

/** 따로 띄운 창 안이면 true. */
export const HostedWindowContext = createContext(false);

/**
 * 지금 그리는 곳이 따로 띄운 창 안인지 읽습니다.
 * @returns {boolean} 따로 띄운 창 안이면 true
 */
export function useIsHostedWindow(): boolean {
  return useContext(HostedWindowContext);
}
