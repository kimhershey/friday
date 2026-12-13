/**
 * @file HostedSetup.tsx
 * @description 판마다 창을 따로 띄울 때의 첫 설정 화면 — 마치기 전에는 주 모니터를 덮는 창 하나에 첫 설정 화면을 그립니다(UI-18, UX-01~03).
 * @module features/first-run/components/hosted-setup/HostedSetup
 *
 * 첫 설정 화면이 떠 있는지를 다른 창에 알려, 그동안 판의 창들이 뜨지 않고 가운데 마크가 겹쳐 보이지 않게 합니다.
 * 첫 설정을 마쳤거나 처음부터 필요 없으면 창을 띄우지 않습니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { HostedFrame } from "@/common/components/hosted-frame/HostedFrame";
import { useAvailableScreen } from "@/common/hooks/useAvailableScreen";
import { usePublishedState } from "@/common/hooks/useWindowBus";
import type { HostHome } from "@/common/lib/hostWindow";
import { SETUP_ACTIVE_TOPIC } from "@/common/lib/windowBus";
import { FirstRunScreen } from "@/features/first-run/components/first-run-screen/FirstRunScreen";
import type { SetupStatus } from "@/features/first-run/types/setup";

import styles from "./HostedSetup.module.css";

/** 창의 이름. 호스트 에이전트의 판 이름(setup)과 같습니다. */
const WINDOW_NAME = "setup";

/** 첫 설정 화면은 모니터의 왼쪽 위에서 시작해 쓸 수 있는 자리를 다 씁니다. */
const HOME: HostHome = { align: "left", x: 0, y: 0, stack: null, order: 0 };

type HostedSetupProps = {
  /** 웹 서버가 읽어 둔, 아직 마치지 않은 첫 설정의 상태. 마쳤거나 읽지 못했으면 null */
  initialStatus: SetupStatus | null;
};

/**
 * 첫 설정 화면을 그립니다.
 * @param {HostedSetupProps} props - 아직 마치지 않은 첫 설정의 상태
 * @returns {ReactNode} 모니터를 덮는 첫 설정 화면. 필요 없으면 창이 뜨지 않습니다.
 */
export function HostedSetup({ initialStatus }: HostedSetupProps): ReactNode {
  const [isDone, setIsDone] = useState(false);
  const screen = useAvailableScreen();
  const isActive = initialStatus !== null && !isDone;
  usePublishedState(SETUP_ACTIVE_TOPIC, { isActive });

  return (
    <HostedFrame
      frame={{
        name: WINDOW_NAME,
        home: HOME,
        place: null,
        isReady: true,
        isShown: isActive,
        takesFocus: true,
        isDraggable: false,
      }}
      width={screen.width}
      height={screen.height}
      isWholeScreen
    >
      {isActive && (
        <div className={styles.screen}>
          <FirstRunScreen initialStatus={initialStatus} onDone={() => setIsDone(true)} />
        </div>
      )}
    </HostedFrame>
  );
}
