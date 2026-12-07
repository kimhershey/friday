/**
 * @file HotkeysTab.tsx
 * @description 설정 창의 단축키 탭 — 프라이데이 부르기, 음소거, 긴급 정지, 화면 모드 바꾸기의 전역 단축키를 보이고 바꿉니다(시안 WSettings, UI-19).
 * @module features/settings/components/hotkeys-tab/HotkeysTab
 *
 * 단축키는 호스트 에이전트가 Windows에 등록합니다. 잡지 못한 키는 바꾸지 않고 알립니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { HotkeyRow } from "@/features/settings/components/hotkeys-tab/HotkeyRow";
import { useHotkeys } from "@/features/settings/hooks/useHotkeys";
import { HOTKEY_ACTIONS, type HotkeyAction } from "@/features/settings/types/hotkeys";
import { useLocale } from "@/i18n/useLocale";

import styles from "./HotkeysTab.module.css";

/**
 * 단축키 탭을 그립니다.
 * @returns {ReactNode} 일마다의 단축키 줄과 안내
 */
export function HotkeysTab(): ReactNode {
  const { strings } = useLocale();
  const view = useHotkeys();
  // 새 키를 기다리는 줄. 한 번에 한 줄만 기다립니다.
  const [capturing, setCapturing] = useState<HotkeyAction | null>(null);
  const labels = strings.settings.hotkeys;
  const { status } = view;

  if (status === null && view.noticeCode === null) {
    return <p className={styles.hint}>{labels.loading}</p>;
  }

  // 단축키를 볼 수 없는 까닭. 볼 수 있거나 아직 읽지 못했으면 적지 않습니다.
  const unavailableNote =
    status === null || status.availability === "ready"
      ? null
      : labels.unavailable[status.availability];

  const pick = (action: HotkeyAction, keys: string): void => {
    setCapturing(null);
    view.save({ action, keys });
  };

  return (
    <div>
      {HOTKEY_ACTIONS.map((action) => (
        <HotkeyRow
          key={action}
          action={action}
          hotkey={status?.hotkeys.find((hotkey) => hotkey.action === action) ?? null}
          state={{ isCapturing: capturing === action, isDisabled: view.isSaving }}
          actions={{
            onStart: () => setCapturing(action),
            onCancel: () => setCapturing((current) => (current === action ? null : current)),
            onPick: (keys) => pick(action, keys),
          }}
        />
      ))}
      {unavailableNote !== null && (
        <p className={styles.hint} role="status">
          {unavailableNote}
        </p>
      )}
      {view.noticeCode !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
        </p>
      )}
      <p className={styles.hint}>{labels.note}</p>
    </div>
  );
}
