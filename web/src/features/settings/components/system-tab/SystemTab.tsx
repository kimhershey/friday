/**
 * @file SystemTab.tsx
 * @description 설정 창의 시스템 탭 — 표시 언어를 고릅니다(UI-08, 시안 WSettings).
 * @module features/settings/components/system-tab/SystemTab
 */

"use client";

import type { ReactNode } from "react";

import { InfoRow, SelectRow } from "@/features/settings/components/setting-row/SettingRow";
import { isLocaleId, LOCALE_IDS, type LocaleId } from "@/i18n/config";
import { useLocale } from "@/i18n/useLocale";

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
 * @returns {ReactNode} 표시 언어 줄과, 보기만 하는 추론 엔진 설정 줄
 */
export function SystemTab({ locale, isSaving, onChangeLocale }: SystemTabProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.settings.system;
  const options = LOCALE_IDS.map((localeId) => ({ value: localeId, label: labels.locales[localeId] }));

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
      <InfoRow label={labels.engines} value={labels.enginesValue} />
    </>
  );
}
