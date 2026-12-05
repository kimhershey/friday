/**
 * @file FirstRunGate.tsx
 * @description 요청 때 첫 설정을 마쳤는지 읽어, 마치지 않았으면 첫 설정 화면부터 여는 서버 컴포넌트입니다(UI-18).
 * @module features/first-run/components/first-run-gate/FirstRunGate
 *
 * 백엔드에 닿지 못하면 주 화면을 그대로 엽니다. 닿지 못한 까닭은 주 화면의 시스템 판이 알립니다.
 */

import { connection } from "next/server";
import type { ReactNode } from "react";

import { FirstRunSwitch } from "@/features/first-run/components/first-run-gate/FirstRunSwitch";
import { readInitialSetup } from "@/features/first-run/services/setupServer";

type FirstRunGateProps = {
  /** 첫 설정을 마친 뒤에 보일 화면 */
  children: ReactNode;
};

/**
 * 첫 설정을 마쳤는지에 따라 첫 설정 화면이나 하위 화면을 그립니다.
 * @param {FirstRunGateProps} props - 첫 설정을 마친 뒤에 보일 화면
 * @returns {Promise<ReactNode>} 첫 설정 화면 또는 하위 화면
 */
export async function FirstRunGate({ children }: FirstRunGateProps): Promise<ReactNode> {
  // 요청이 올 때까지 기다려, 빌드 때의 상태가 화면에 굳지 않게 합니다.
  await connection();
  const status = await readInitialSetup();

  const needsSetup = status !== null && status.completedAt === null;
  if (!needsSetup) {
    return children;
  }
  return <FirstRunSwitch initialStatus={status}>{children}</FirstRunSwitch>;
}
