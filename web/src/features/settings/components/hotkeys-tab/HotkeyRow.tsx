/**
 * @file HotkeyRow.tsx
 * @description 설정 창의 단축키 탭의 한 줄 — 일의 이름과 지금의 키를 보이고, 바꾸기를 누르면 새 키를 눌러 고르게 합니다(UI-19).
 * @module features/settings/components/hotkeys-tab/HotkeyRow
 */

"use client";

import { useState, type KeyboardEvent, type ReactNode } from "react";

import {
  canRemoveHotkey,
  comboFromPressedKey,
  formatKeyCombo,
} from "@/features/settings/lib/hotkeys";
import type { Hotkey, HotkeyAction } from "@/features/settings/types/hotkeys";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HotkeysTab.module.css";

/** 새 키를 기다리는 동안 알릴 문제: 보조 키가 없음, 쓸 수 없는 키. */
type CaptureProblem = "needs_modifier" | "unsupported";

export type HotkeyRowState = {
  /** 이 줄이 새 키를 기다리는 중인지 */
  isCapturing: boolean;
  /** 바꾸지 못하게 막을지(읽지 못했거나 저장하는 중) */
  isDisabled: boolean;
};

export type HotkeyRowActions = {
  /** 새 키를 기다리기 시작합니다. */
  onStart: () => void;
  /** 기다리기를 그만둡니다. */
  onCancel: () => void;
  /** 새 키 조합을 골랐을 때. 빈 글이면 단축키를 없앱니다. */
  onPick: (keys: string) => void;
};

type HotkeyRowProps = {
  /** 단축키로 시키는 일 */
  action: HotkeyAction;
  /** 그 일의 단축키. 읽지 못했으면 null */
  hotkey: Hotkey | null;
  state: HotkeyRowState;
  actions: HotkeyRowActions;
};

/**
 * 단축키 한 줄을 그립니다.
 * @param {HotkeyRowProps} props - 일, 단축키, 줄의 상태, 동작
 * @returns {ReactNode} 단축키 한 줄
 */
export function HotkeyRow({ action, hotkey, state, actions }: HotkeyRowProps): ReactNode {
  const { strings, t } = useLocale();
  const [problem, setProblem] = useState<CaptureProblem | null>(null);
  const labels = strings.settings.hotkeys;
  const actionName = labels.actions[action];

  const stopCapturing = (): void => {
    setProblem(null);
    actions.onCancel();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>): void => {
    // Tab으로 칸을 떠나는 것은 막지 않습니다. 떠나면 기다리기를 그만둡니다.
    const hasModifier = event.ctrlKey || event.altKey || event.shiftKey || event.metaKey;
    if (event.code === "Tab" && !event.ctrlKey && !event.altKey && !event.metaKey) {
      return;
    }
    event.preventDefault();
    if (event.code === "Escape" && !hasModifier) {
      stopCapturing();
      return;
    }

    // 누른 키를 조합으로 읽습니다. 조합이 되지 못했으면 까닭을 알리고 더 기다립니다.
    const pressed = comboFromPressedKey(event);
    if (pressed.kind === "modifier_only") {
      return;
    }
    if (pressed.kind !== "combo") {
      setProblem(pressed.kind);
      return;
    }
    setProblem(null);
    actions.onPick(pressed.keys);
  };

  // 지금의 키를 보일 글
  let keysText = labels.unknown;
  if (hotkey !== null) {
    keysText = hotkey.keys === "" ? labels.none : formatKeyCombo(hotkey.keys);
  }
  const isUnheard = hotkey !== null && hotkey.keys !== "" && !hotkey.isRegistered;
  const canChange = hotkey !== null && !state.isDisabled;

  return (
    <div className={styles.row}>
      <div className={styles.label}>
        {actionName}
        {action === "stop" && <span className={styles.hint}>{labels.stopHint}</span>}
        {isUnheard && <span className={styles.warning}>{labels.notRegistered}</span>}
        {state.isCapturing && problem !== null && (
          <span className={styles.warning} role="alert">
            {labels.problems[problem]}
          </span>
        )}
      </div>

      {state.isCapturing ? (
        <button
          type="button"
          className={styles.capture}
          autoFocus
          onKeyDown={handleKeyDown}
          onBlur={stopCapturing}
          onClick={stopCapturing}
        >
          {labels.waiting}
        </button>
      ) : (
        <div className={styles.controls}>
          <kbd className={hotkey?.keys ? styles.keys : styles.keysEmpty}>{keysText}</kbd>
          <button
            type="button"
            className={styles.button}
            disabled={!canChange}
            aria-label={t("settings.hotkeys.changeLabel", { action: actionName })}
            onClick={actions.onStart}
          >
            {labels.change}
          </button>
          {hotkey !== null && canRemoveHotkey(hotkey) && (
            <button
              type="button"
              className={styles.button}
              disabled={!canChange}
              aria-label={t("settings.hotkeys.removeLabel", { action: actionName })}
              onClick={() => actions.onPick("")}
            >
              {labels.remove}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
