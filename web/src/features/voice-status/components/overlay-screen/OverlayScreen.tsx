/**
 * @file OverlayScreen.tsx
 * @description 상태 표시 화면 — 호스트 에이전트가 다른 창 위에 띄우는, 막과 마크만 있는 투명한 화면입니다(UI-10).
 * @module features/voice-status/components/overlay-screen/OverlayScreen
 *
 * 메뉴와 판이 없고 입력을 받지 않습니다. 호출된 동안에만 막과 마크를 그립니다.
 * 프라이데이가 방금 다룬 창이 이 모니터에 있으면 테두리와 꼬리표를 그립니다(UI-16).
 */

"use client";

import { useMemo, type ReactNode } from "react";

import { UI_SETTINGS_EVENT } from "@/common/theme/uiSettings";
import { useUiSettingsReceiver } from "@/common/theme/useUiSettingsReceiver";
import { OperatingWindowMark } from "@/features/operating-mark/components/operating-window-mark/OperatingWindowMark";
import { useOperatingMark } from "@/features/operating-mark/hooks/useOperatingMark";
import { OPERATING_EVENT } from "@/features/operating-mark/types/operatingMark";
import { VoiceStage } from "@/features/voice-status/components/voice-stage/VoiceStage";
import {
  useVoiceStatus,
  type StatusStreamTaps,
} from "@/features/voice-status/hooks/useVoiceStatus";

import styles from "./OverlayScreen.module.css";

type OverlayScreenProps = {
  /** 마크 없이 막만 그릴지. 주 모니터가 아닌 모니터의 창에서 켭니다(UI-11). */
  isVeilOnly?: boolean;
};

/**
 * 상태 표시 화면을 그립니다.
 * @param {OverlayScreenProps} props - 막만 그릴지
 * @returns {ReactNode} 막과 마크
 */
export function OverlayScreen({ isVeilOnly = false }: OverlayScreenProps): ReactNode {
  const receiveUiSettings = useUiSettingsReceiver();
  // 설정 창에서 바꾼 테마와 표시 언어를 이 창에도 입힙니다. 이 창은 오래 떠 있어 다시 열리지 않습니다.
  const operating = useOperatingMark();
  const { receive: receiveOperating, reset: resetOperating } = operating;
  const streamTaps = useMemo<StatusStreamTaps>(
    () => ({
      events: { [OPERATING_EVENT]: receiveOperating, [UI_SETTINGS_EVENT]: receiveUiSettings },
      onDown: resetOperating,
    }),
    [receiveOperating, receiveUiSettings, resetOperating],
  );
  const presence = useVoiceStatus(streamTaps);

  return (
    <main className={styles.overlay}>
      <VoiceStage
        mode="minimized"
        status={presence.status}
        levels={presence.levels}
        isMarkHidden={isVeilOnly}
      />
      <OperatingWindowMark target={operating.target} />
    </main>
  );
}
