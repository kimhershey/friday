/**
 * @file HostedFloat.tsx
 * @description 메뉴와 기능 창을 작은 창 가득 그립니다. 한 번에 하나를 보이고, 닫혀 있으면 창을 띄우지 않습니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedFloat
 *
 * 어느 창이 열렸는지는 이 창이 쥐고 다른 창에 알립니다. 다른 창의 단추(메뉴 단추)가 열어 달라고 하거나,
 * 말로 기능 창을 열고 닫으라고 하면(UI-17) 그대로 따릅니다. 창의 자리는 안에 보이는 메뉴나 기능 창마다 따로 기억합니다.
 * 기능 창은 오른쪽 아래 모서리를 끌어 크기를 바꾸고, 크기도 창마다 따로 기억합니다(UX-02). 메뉴는 크기를 바꾸지 않습니다.
 */

"use client";

import { useCallback, useMemo, useState, type ReactNode } from "react";

import { HostedFrame, type HostedFrameResize } from "@/common/components/hosted-frame/HostedFrame";
import { useBusNews, usePublishedState } from "@/common/hooks/useWindowBus";
import {
  CHAT_REQUEST_TOPIC,
  OPEN_WINDOW_REQUEST_TOPIC,
  OPEN_WINDOW_TOPIC,
  getWindowBus,
} from "@/common/lib/windowBus";
import { useApprovals } from "@/features/approval/hooks/useApprovals";
import { APPROVALS_EVENT } from "@/features/approval/services/approvalClient";
import { HudWindows } from "@/features/hud/components/hud-windows/HudWindows";
import { readHostWindow } from "@/common/lib/hostWindow";
import { useHostedPanelShape } from "@/features/hud/hooks/useHostedPanelShape";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import type { WindowPlaces } from "@/features/hud/hooks/useWindowPositions";
import { FLOAT_MIN_SIZE, PANEL_HOMES, parseOpenWindow } from "@/features/hud/lib/hostedPanels";
import { applyWindowCommand, parseWindowCommand } from "@/features/hud/lib/windowCommand";
import { toWindowName } from "@/features/hud/lib/windowPositions";
import { WINDOW_EVENT, type OpenWindow } from "@/features/hud/types/windows";
import type { StatusStreamTaps } from "@/features/voice-status/hooks/useVoiceStatus";
import type { SecondaryViewControl } from "@/features/voice-status/types/voiceStatus";

/** 닫혀 있는 동안 창의 이름으로 알리는 값. 크기가 0이라 창은 뜨지 않습니다. */
const CLOSED_NAME = "menu";

/** 따로 띄운 창 안에서는 이 화면이 자리를 잡지 않으므로, 떠 있는 창의 틀에는 빈 자리를 넘깁니다. */
const NO_PLACEMENT = { saved: null, onSettle: (): void => undefined };

/**
 * 메뉴와 기능 창을 그립니다.
 * @returns {ReactNode} 작은 창 가득 그린 메뉴나 기능 창
 */
export function HostedFloat(): ReactNode {
  const [openWindow, setOpenWindow] = useState<OpenWindow>(null);
  usePublishedState(OPEN_WINDOW_TOPIC, { window: openWindow });
  const approvals = useApprovals();
  const { receive: receiveApprovals, reset: resetApprovals } = approvals;

  // 말로 기능 창을 열거나 닫으라고 하면 그대로 따릅니다(UI-17). 모양이 다른 알림은 흘려보냅니다.
  const receiveWindowCommand = useCallback((data: unknown): void => {
    const command = parseWindowCommand(data);
    if (command === null) {
      return;
    }
    setOpenWindow((current) => applyWindowCommand(current, command));
  }, []);
  const taps = useMemo<StatusStreamTaps>(
    () => ({
      events: { [APPROVALS_EVENT]: receiveApprovals, [WINDOW_EVENT]: receiveWindowCommand },
      onDown: resetApprovals,
    }),
    [receiveApprovals, receiveWindowCommand, resetApprovals],
  );
  const presence = useHostedStream(taps);

  // 다른 창의 단추가 열거나 닫아 달라고 한 것.
  const takeRequest = useCallback((value: unknown): void => {
    const asked = parseOpenWindow(value);
    if (asked !== null) {
      setOpenWindow(asked.window);
    }
  }, []);
  useBusNews(OPEN_WINDOW_REQUEST_TOPIC, takeRequest);

  const places = useHostedPlaces();
  // 창의 자리는 안에 보이는 메뉴나 기능 창의 이름으로 기억합니다.
  const name = (openWindow === null ? null : toWindowName(openWindow)) ?? CLOSED_NAME;
  const shape = useHostedPanelShape(name);
  // "처음 자리로"는 접은 상태와 크기도 되돌리므로, 옮긴 창이 없어도 모양을 바꾼 창이 있으면 켭니다.
  const { hasShaped } = shape;
  const windowPlaces = useMemo<WindowPlaces>(() => {
    const control = { ...places.control, hasMoved: places.control.hasMoved || hasShaped };
    return { placementOf: () => NO_PLACEMENT, control };
  }, [places.control, hasShaped]);
  const secondary = useMemo<SecondaryViewControl>(
    () => ({ view: presence.secondaryView, change: presence.changeSecondaryView }),
    [presence.secondaryView, presence.changeSecondaryView],
  );
  /** 대화 판의 창에 대신 적어 보내 달라고 하고, 답이 보이게 열려 있던 창을 닫습니다. */
  const askChat = useCallback((text: string): void => {
    getWindowBus().send(CHAT_REQUEST_TOPIC, { text });
    setOpenWindow(null);
  }, []);

  const place = places.placeOf(name);
  const isAtHome = place === null;

  /**
   * 처음 자리의 창은 오른쪽 가장자리에 붙어 있어, 넓히면 왼쪽으로 자랍니다. 모서리가 마우스를 따라오도록
   * 크기를 바꾸기 전에 지금 자리를 옮긴 자리로 붙박아 둡니다(창을 띄운 쪽에 0만큼 옮겨 달라고 함).
   */
  const pin = useCallback((): void => {
    if (isAtHome) {
      readHostWindow(window)?.nudge(0, 0);
    }
  }, [isAtHome]);
  const { remember, resizeLabel } = shape;
  const resize = useMemo<HostedFrameResize>(
    () => ({ min: FLOAT_MIN_SIZE, label: resizeLabel, onStart: pin, onCommit: remember }),
    [resizeLabel, pin, remember],
  );
  const canResize = openWindow !== null && openWindow !== "menu";
  const size = canResize ? shape.size : null;

  return (
    <HostedFrame
      frame={{
        name,
        home: PANEL_HOMES.float,
        place,
        isReady: places.isLoaded && shape.isLoaded,
        isShown: openWindow !== null,
        takesFocus: true,
      }}
      width={size?.width}
      height={size?.height}
      isSized={size !== null}
      resize={canResize ? resize : undefined}
    >
      <HudWindows
        openWindow={openWindow}
        onChangeWindow={setOpenWindow}
        onAskChat={askChat}
        approvals={approvals}
        secondary={secondary}
        windowPlaces={windowPlaces}
        onMinimize={() => presence.changeScreenMode("minimized")}
        showsDock={false}
      />
    </HostedFrame>
  );
}
