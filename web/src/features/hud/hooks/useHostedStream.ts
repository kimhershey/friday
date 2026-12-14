/**
 * @file useHostedStream.ts
 * @description 판마다 따로 띄운 창이 상태 스트림을 받는 훅입니다 — 어느 창이든 다른 창에서 바꾼 화면 설정(테마, 표시 언어)을 따릅니다(UX-01~03).
 * @module features/hud/hooks/useHostedStream
 *
 * 창이 여럿이어도 스트림의 연결은 하나입니다(common/services/sharedEventStream).
 */

"use client";

import { useMemo } from "react";

import { UI_SETTINGS_EVENT } from "@/common/theme/uiSettings";
import { useUiSettingsReceiver } from "@/common/theme/useUiSettingsReceiver";
import {
  useVoiceStatus,
  type StatusStreamTaps,
  type VoicePresence,
} from "@/features/voice-status/hooks/useVoiceStatus";

/**
 * 상태 스트림을 받아 화면 설정을 이 창에 입히고, 이 창이 쓰는 다른 사건을 이어 줍니다.
 * @param {StatusStreamTaps} [taps] - 이 창이 더 받을 사건과, 스트림이 끊겼을 때 할 일.
 *   사건 이름은 처음 그릴 때의 것만 쓰므로, 그릴 때마다 같은 이름을 넘겨야 합니다.
 * @returns {VoicePresence} 음성 상태, 화면 모드, 말로 시작한 턴과 그것을 바꾸는 동작
 */
export function useHostedStream(taps?: StatusStreamTaps): VoicePresence {
  const receiveUiSettings = useUiSettingsReceiver();
  const allTaps = useMemo<StatusStreamTaps>(
    () => ({
      events: { ...taps?.events, [UI_SETTINGS_EVENT]: receiveUiSettings },
      onDown: taps?.onDown,
    }),
    [taps, receiveUiSettings],
  );
  return useVoiceStatus(allTaps);
}
