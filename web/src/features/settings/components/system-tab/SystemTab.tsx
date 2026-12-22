/**
 * @file SystemTab.tsx
 * @description 설정 창의 시스템 탭 — 표시 언어를 고르고, 로그인해 둘 프라이데이의 Chrome 창을 띄우고, 기억 최대 개수를 정합니다(UI-08, WB-06, CH-05, 시안 WSettings).
 * @module features/settings/components/system-tab/SystemTab
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  ActionRow,
  InfoRow,
  SelectRow,
} from "@/features/settings/components/setting-row/SettingRow";
import { CallNameRow } from "@/features/settings/components/call-name-row/CallNameRow";
import { MemoryLimitRow } from "@/features/settings/components/system-tab/MemoryLimitRow";
import { useBrowserWindow } from "@/features/settings/hooks/useBrowserWindow";
import { useMemoryLimit } from "@/features/settings/hooks/useMemoryLimit";
import { useUserProfile } from "@/features/settings/hooks/useUserProfile";
import { isLocaleId, LOCALE_IDS, type LocaleId } from "@/i18n/config";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SystemTab.module.css";

type SystemTabProps = {
  /** 지금의 표시 언어 */
  locale: LocaleId;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 표시 언어를 골랐을 때 */
  onChangeLocale: (locale: LocaleId) => void;
};

/**
 * 시스템 탭을 그립니다.
 * @param {SystemTabProps} props - 표시 언어, 상태, 고르는 함수
 * @returns {ReactNode} 표시 언어 줄, 프라이데이 브라우저 줄, 부르는 이름 줄, 기억 최대 개수 줄, 보기만 하는 추론 엔진 설정 줄
 */
export function SystemTab({ locale, isSaving, onChangeLocale }: SystemTabProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.settings.system;
  const options = LOCALE_IDS.map((localeId) => ({ value: localeId, label: labels.locales[localeId] }));
  const browser = useBrowserWindow();
  const memoryLimit = useMemoryLimit();
  const profile = useUserProfile();

  const change = (value: string): void => {
    if (isLocaleId(value)) {
      onChangeLocale(value);
    }
  };

  return (
    <>
      <SelectRow
        label={labels.locale}
        value={locale}
        options={options}
        isDisabled={isSaving}
        onChange={change}
      />
      {/* 사용자의 Chrome 로그인은 옮기지 않으므로, 필요한 사이트에만 이 창에서 직접 로그인해 둡니다. */}
      <ActionRow
        label={labels.browser}
        hint={labels.browserHint}
        action={browser.isOpening ? labels.browserOpening : labels.browserAction}
        isDisabled={browser.isOpening}
        onAction={browser.open}
      />
      {browser.noticeCode !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(labels.browserNotices, browser.noticeCode, labels.browserNotices.fallback)}
        </p>
      )}
      <CallNameRow view={profile} />
      <MemoryLimitRow view={memoryLimit} />
      <InfoRow label={labels.engines} value={labels.enginesValue} />
    </>
  );
}
