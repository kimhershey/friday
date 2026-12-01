/**
 * @file HudWindows.tsx
 * @description 주 화면의 메뉴 단추와 그 위에 떠 있는 창(메뉴, 기능 창) — 한 번에 창 하나를 엽니다.
 * @module features/hud/components/hud-windows/HudWindows
 */

"use client";

import { useState, type ReactNode } from "react";

import { FloatingWindow, type FloatingWindowLabels } from "@/common/components/floating-window/FloatingWindow";
import { MenuWindow } from "@/features/hud/components/menu-window/MenuWindow";
import type { OpenWindow } from "@/features/hud/types/windows";
import { MemoryWindowBody } from "@/features/memory/components/memory-window/MemoryWindowBody";
import { ModelsWindowBody } from "@/features/models/components/models-window/ModelsWindowBody";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HudWindows.module.css";

const MENU_TITLE_ID = "hud-menu-window-title";
const FEATURE_TITLE_ID = "hud-feature-window-title";

/**
 * 메뉴 단추와 열린 창을 그립니다.
 * @returns {ReactNode} 메뉴 단추와 떠 있는 창
 */
export function HudWindows(): ReactNode {
  const { strings } = useLocale();
  const [openWindow, setOpenWindow] = useState<OpenWindow>(null);
  const labels = strings.hud;
  const windowLabels: FloatingWindowLabels = labels.window;

  const close = (): void => setOpenWindow(null);
  const openMenu = (): void => setOpenWindow("menu");
  /** 메뉴 단추: 메뉴가 열려 있으면 닫고, 아니면 엽니다. */
  const toggleMenu = (): void => setOpenWindow((current) => (current === "menu" ? null : "menu"));

  return (
    <>
      <div className={styles.topRight}>
        <button
          type="button"
          className={styles.menuButton}
          aria-expanded={openWindow === "menu"}
          onClick={toggleMenu}
        >
          {labels.menuButton}
        </button>
      </div>

      {openWindow === "menu" && (
        <FloatingWindow
          titleId={MENU_TITLE_ID}
          title={labels.menu.title}
          labels={windowLabels}
          isAutoHeight
          onClose={close}
        >
          <MenuWindow onOpen={setOpenWindow} />
        </FloatingWindow>
      )}

      {openWindow === "models" && (
        <FloatingWindow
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
          titleId={FEATURE_TITLE_ID}
          title={labels.menu.items.memory.name}
          labels={windowLabels}
          onOpenMenu={openMenu}
          onClose={close}
        >
          <MemoryWindowBody />
        </FloatingWindow>
      )}
    </>
  );
}
