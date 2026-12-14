/**
 * @file HostedSetupGate.tsx
 * @description 판마다 창을 따로 띄울 때, 요청 때 첫 설정을 마쳤는지 읽어 첫 설정 화면의 창과 판의 창을 가르는 서버 컴포넌트입니다(UI-18, UX-01~03).
 * @module features/first-run/components/first-run-gate/HostedSetupGate
 *
 * 첫 설정을 마치지 않았으면 첫 설정 화면의 창만 뜨고, 판의 창들은 마칠 때까지 기다립니다.
 * 백엔드에 닿지 못하면 판을 그대로 엽니다. 닿지 못한 까닭은 시스템 판이 알립니다.
 */

import { connection } from "next/server";
import type { ReactNode } from "react";

import { HostedSetup } from "@/features/first-run/components/hosted-setup/HostedSetup";
import { HostedSetupHold } from "@/features/first-run/components/hosted-setup/HostedSetupHold";
import { readInitialSetup } from "@/features/first-run/services/setupServer";

type HostedSetupGateProps = {
  /** 이 창이 첫 설정 화면의 창인지. 아니면 판의 창입니다. */
  isSetupWindow: boolean;
  /** 판의 창에서, 첫 설정을 마친 뒤에 보일 판 */
  children?: ReactNode;
};

/**
 * 첫 설정을 마쳤는지에 따라 첫 설정 화면이나 판을 그립니다.
 * @param {HostedSetupGateProps} props - 첫 설정 화면의 창인지와, 마친 뒤에 보일 판
 * @returns {Promise<ReactNode>} 첫 설정 화면 또는 판
 */
export async function HostedSetupGate({
  isSetupWindow,
  children,
}: HostedSetupGateProps): Promise<ReactNode> {
  // 요청이 올 때까지 기다려, 빌드 때의 상태가 화면에 굳지 않게 합니다.
  await connection();
  const status = await readInitialSetup();
  const needsSetup = status !== null && status.completedAt === null;

  if (isSetupWindow) {
    return <HostedSetup initialStatus={needsSetup ? status : null} />;
  }
  return <HostedSetupHold isHeld={needsSetup}>{children}</HostedSetupHold>;
}
