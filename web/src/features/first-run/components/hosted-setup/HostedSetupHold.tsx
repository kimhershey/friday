/**
 * @file HostedSetupHold.tsx
 * @description 판마다 창을 따로 띄울 때, 첫 설정을 마칠 때까지 판의 창을 띄우지 않고 기다립니다(UI-18, UX-01~03).
 * @module features/first-run/components/hosted-setup/HostedSetupHold
 *
 * 첫 설정 화면은 다른 창에 뜹니다. 그 창이 첫 설정을 마쳤다고 알리면 판을 그립니다.
 */

"use client";

import type { ReactNode } from "react";

import { useBusState } from "@/common/hooks/useWindowBus";
import { SETUP_ACTIVE_TOPIC, readBusFlag } from "@/common/lib/windowBus";

type HostedSetupHoldProps = {
  /** 화면을 처음 그릴 때 첫 설정을 마치지 않았는지 */
  isHeld: boolean;
  /** 첫 설정을 마친 뒤에 보일 판 */
  children: ReactNode;
};

/** 첫 설정 화면이 떠 있는지 읽습니다. */
function parseSetupActive(value: unknown): boolean | null {
  return readBusFlag(value, "isActive");
}

/**
 * 첫 설정을 마친 뒤에만 판을 그립니다.
 * @param {HostedSetupHoldProps} props - 처음에 기다려야 하는지와, 마친 뒤에 보일 판
 * @returns {ReactNode} 판. 기다리는 동안에는 아무것도 그리지 않아 창이 뜨지 않습니다.
 */
export function HostedSetupHold({ isHeld, children }: HostedSetupHoldProps): ReactNode {
  const isSetupActive = useBusState(SETUP_ACTIVE_TOPIC, parseSetupActive);
  // 첫 설정 화면의 창이 마쳤다고 알릴 때까지 기다립니다. 아직 소식이 없으면 처음 읽은 값을 따릅니다.
  const isWaiting = isHeld && isSetupActive !== false;
  if (isWaiting) {
    return null;
  }
  return children;
}
