/**
 * @file MemoryToggles.tsx
 * @description 기억 창(FW-02)의 두 스위치 — 대화에서 자동으로 기억하기와 기억을 대답에 쓰기를 켜고 끕니다.
 * @module features/memory/components/memory-toggles/MemoryToggles
 */

"use client";

import type { ReactNode } from "react";

import type { MemorySettingKey, MemorySettings } from "@/features/memory/types/memory";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MemoryToggles.module.css";

const SETTING_KEYS: readonly MemorySettingKey[] = ["autoSave", "autoUse"];

type MemoryTogglesProps = {
  settings: MemorySettings;
  onChange: (key: MemorySettingKey, value: boolean) => Promise<void>;
};

/**
 * 기억 설정의 스위치 두 줄을 그립니다.
 * @param {MemoryTogglesProps} props - 지금 설정과 바꾸는 동작
 * @returns {ReactNode} 스위치 두 줄
 */
export function MemoryToggles({ settings, onChange }: MemoryTogglesProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.memory.toggles;

  return (
    <div>
      {SETTING_KEYS.map((key) => (
        <label key={key} className={styles.row}>
          <span className={styles.label}>{labels[key]}</span>
          <input
            type="checkbox"
            role="switch"
            className={styles.toggle}
            checked={settings[key]}
            onChange={(event) => void onChange(key, event.target.checked)}
          />
        </label>
      ))}
    </div>
  );
}
