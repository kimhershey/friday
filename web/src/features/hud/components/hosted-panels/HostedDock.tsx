/**
 * @file HostedDock.tsx
 * @description 메뉴 단추와 최소화 단추의 줄을 작은 창 가득 그립니다(UX-01~03).
 * @module features/hud/components/hosted-panels/HostedDock
 *
 * 메뉴는 다른 창(메뉴와 기능 창의 창)이 그리므로, 메뉴 단추는 그 창에 열거나 닫아 달라고 알립니다.
 */

"use client";

import type { ReactNode } from "react";

import { HostedFrame } from "@/common/components/hosted-frame/HostedFrame";
import { useBusState } from "@/common/hooks/useWindowBus";
import {
  OPEN_WINDOW_REQUEST_TOPIC,
  OPEN_WINDOW_TOPIC,
  getWindowBus,
} from "@/common/lib/windowBus";
import { HudDock } from "@/features/hud/components/hud-dock/HudDock";
import { useHostedPlaces } from "@/features/hud/hooks/useHostedPlaces";
import { useHostedStream } from "@/features/hud/hooks/useHostedStream";
import { PANEL_HOMES, parseOpenWindow } from "@/features/hud/lib/hostedPanels";
import type { OpenWindow } from "@/features/hud/types/windows";

import styles from "./HostedPanels.module.css";

const PANEL_ID = "dock";

/**
 * 단추 줄을 그립니다.
 * @returns {ReactNode} 작은 창 가득 그린 단추 줄
 */
export function HostedDock(): ReactNode {
  const presence = useHostedStream();
  const places = useHostedPlaces();
  const openWindow = useBusState(OPEN_WINDOW_TOPIC, parseOpenWindow)?.window ?? null;
  const isMenuOpen = openWindow === "menu";

  /** 메뉴 단추: 메뉴가 열려 있으면 닫고, 아니면 열어 달라고 알립니다. */
  const toggleMenu = (): void => {
    const next: OpenWindow = isMenuOpen ? null : "menu";
    getWindowBus().send(OPEN_WINDOW_REQUEST_TOPIC, { window: next });
  };

  return (
    <HostedFrame
      frame={{
        name: PANEL_ID,
        home: PANEL_HOMES[PANEL_ID],
        place: places.placeOf(PANEL_ID),
        isReady: places.isLoaded,
        isShown: true,
        takesFocus: false,
      }}
      hasGrip
    >
      <div className={styles.dock}>
        <HudDock
          isMenuOpen={isMenuOpen}
          onToggleMenu={toggleMenu}
          onMinimize={() => presence.changeScreenMode("minimized")}
        />
      </div>
    </HostedFrame>
  );
}
