/**
 * @file HudWindows.tsx
 * @description 주 화면의 메뉴 단추, 최소화 단추와 그 위에 떠 있는 창(메뉴, 기능 창) — 한 번에 창 하나를 엽니다. 어느 창이 열렸는지는 주 화면이 쥡니다. 판마다 창을 따로 띄울 때는 단추 줄 없이 열린 창만 그립니다(UX-01~03).
 * @module features/hud/components/hud-windows/HudWindows
 */

"use client";

import type { ReactNode } from "react";

import { FloatingWindow, type FloatingWindowLabels } from "@/common/components/floating-window/FloatingWindow";
import { ActivityWindowBody } from "@/features/activity/components/activity-window/ActivityWindowBody";
import { ApprovalsWindowBody } from "@/features/approval/components/approvals-window/ApprovalsWindowBody";
import type { ApprovalsView } from "@/features/approval/hooks/useApprovals";
import { DataWindowBody } from "@/features/feedback/components/data-window/DataWindowBody";
import { HudDock } from "@/features/hud/components/hud-dock/HudDock";
import { MenuWindow } from "@/features/hud/components/menu-window/MenuWindow";
import type { WindowPlaces } from "@/features/hud/hooks/useWindowPositions";
import type { OpenWindow } from "@/features/hud/types/windows";
import { JobsWindowBody } from "@/features/jobs/components/jobs-window/JobsWindowBody";
import { MemoryWindowBody } from "@/features/memory/components/memory-window/MemoryWindowBody";
import { ModelsWindowBody } from "@/features/models/components/models-window/ModelsWindowBody";
import { SchedulesWindowBody } from "@/features/schedule/components/schedules-window/SchedulesWindowBody";
import { SettingsWindowBody } from "@/features/settings/components/settings-window/SettingsWindowBody";
import { ToolsWindowBody } from "@/features/tools/components/tools-window/ToolsWindowBody";
import type { SecondaryViewControl } from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HudWindows.module.css";

const MENU_TITLE_ID = "hud-menu-window-title";
const FEATURE_TITLE_ID = "hud-feature-window-title";

type HudWindowsProps = {
  /** 지금 열린 창. 없으면 null */
  openWindow: OpenWindow;
  /** 여는 창을 바꿉니다. null이면 닫습니다. */
  onChangeWindow: (next: OpenWindow) => void;
  /** 대화 판에 대신 적어 보냅니다. 작업 창의 절차 실행 단추가 씁니다. */
  onAskChat: (text: string) => void;
  /** 기다리는 승인 요청과 그것에 답하는 동작. 승인과 권한 창에 넘깁니다. */
  approvals: ApprovalsView;
  /** 보조 모니터에 띄울 것과 그것을 바꾸는 동작. 설정 창에 넘깁니다. */
  secondary: SecondaryViewControl;
  /** 창마다 기억해 둔 자리와, 처음 자리로 되돌리는 동작(UI-17) */
  windowPlaces: WindowPlaces;
  /** 최소화 단추를 눌렀을 때. 화면을 최소화·음성 모드로 바꿉니다. */
  onMinimize: () => void;
  /** 메뉴 단추와 최소화 단추의 줄을 그릴지. 단추 줄을 다른 창에 따로 띄울 때 끕니다. */
  showsDock?: boolean;
};

/**
 * 메뉴 단추, 최소화 단추와 열린 창을 그립니다.
 * @param {HudWindowsProps} props - 열린 창과 그것을 바꾸는 함수, 대화 판에 적어 보내는 함수, 기다리는 승인 요청, 보조 모니터에 띄울 것, 창의 자리, 최소화 단추의 동작
 * @returns {ReactNode} 단추 줄과 떠 있는 창
 */
export function HudWindows({
  openWindow,
  onChangeWindow,
  onAskChat,
  approvals,
  secondary,
  windowPlaces,
  onMinimize,
  showsDock = true,
}: HudWindowsProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.hud;
  const windowLabels: FloatingWindowLabels = labels.window;

  const close = (): void => onChangeWindow(null);
  const openMenu = (): void => onChangeWindow("menu");
  const openActivity = (): void => onChangeWindow("activity");
  const openApprovals = (): void => onChangeWindow("approvals");
  const openTools = (): void => onChangeWindow("tools");
  /** 메뉴 단추: 메뉴가 열려 있으면 닫고, 아니면 엽니다. */
  const toggleMenu = (): void => {
    if (openWindow === "menu") {
      onChangeWindow(null);
      return;
    }
    onChangeWindow("menu");
  };

  return (
    <>
      {showsDock && (
        <div className={styles.topRight}>
          <HudDock
            isMenuOpen={openWindow === "menu"}
            onToggleMenu={toggleMenu}
            onMinimize={onMinimize}
          />
        </div>
      )}

      {openWindow === "menu" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("menu")}
          titleId={MENU_TITLE_ID}
          title={labels.menu.title}
          labels={windowLabels}
          isAutoHeight
          onClose={close}
        >
          <MenuWindow onOpen={onChangeWindow} />
        </FloatingWindow>
      )}

      {openWindow === "models" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("models")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.models.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <ModelsWindowBody />
        </FloatingWindow>
      )}

      {openWindow === "memory" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("memory")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.memory.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <MemoryWindowBody />
        </FloatingWindow>
      )}

      {openWindow === "approvals" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("approvals")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.approvals.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <ApprovalsWindowBody
            approvals={approvals}
            onOpenActivity={openActivity}
            onOpenTools={openTools}
          />
        </FloatingWindow>
      )}

      {openWindow === "jobs" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("jobs")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.jobs.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <JobsWindowBody onOpenRelated={onChangeWindow} onAsk={onAskChat} />
        </FloatingWindow>
      )}

      {openWindow === "activity" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("activity")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.activity.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <ActivityWindowBody />
        </FloatingWindow>
      )}

      {openWindow === "tools" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("tools")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.tools.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <ToolsWindowBody onOpenApprovals={openApprovals} />
        </FloatingWindow>
      )}

      {openWindow === "schedules" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("schedules")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.schedules.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <SchedulesWindowBody />
        </FloatingWindow>
      )}

      {openWindow === "trainingData" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("trainingData")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.trainingData.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <DataWindowBody />
        </FloatingWindow>
      )}

      {openWindow === "settings" && (
        <FloatingWindow
          placement={windowPlaces.placementOf("settings")}
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.settings.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <SettingsWindowBody
            onOpenApprovals={openApprovals}
            secondary={secondary}
            windowPlaces={windowPlaces.control}
          />
        </FloatingWindow>
      )}
    </>
  );
}
