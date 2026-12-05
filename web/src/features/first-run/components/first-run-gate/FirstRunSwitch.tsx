/**
 * @file FirstRunSwitch.tsx
 * @description 첫 설정을 마칠 때까지 첫 설정 화면을 보이고, 마치면 주 화면으로 바꿉니다.
 * @module features/first-run/components/first-run-gate/FirstRunSwitch
 */

"use client";

import { useState, type ReactNode } from "react";

import { FirstRunScreen } from "@/features/first-run/components/first-run-screen/FirstRunScreen";
import type { SetupStatus } from "@/features/first-run/types/setup";

type FirstRunSwitchProps = {
  /** 웹 서버가 읽어 둔, 아직 마치지 않은 첫 설정의 상태 */
  initialStatus: SetupStatus;
  /** 첫 설정을 마친 뒤에 보일 화면 */
  children: ReactNode;
};

/**
 * 첫 설정 화면과 주 화면 가운데 하나를 그립니다.
 * @param {FirstRunSwitchProps} props - 처음의 상태와, 마친 뒤에 보일 화면
 * @returns {ReactNode} 첫 설정 화면. 마쳤으면 하위 화면
 */
export function FirstRunSwitch({ initialStatus, children }: FirstRunSwitchProps): ReactNode {
  const [isDone, setIsDone] = useState(false);

  if (isDone) {
    return children;
  }
  return <FirstRunScreen initialStatus={initialStatus} onDone={() => setIsDone(true)} />;
}
