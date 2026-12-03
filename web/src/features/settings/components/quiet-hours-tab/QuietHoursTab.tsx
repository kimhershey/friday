/**
 * @file QuietHoursTab.tsx
 * @description 설정 창의 조용한 시간 탭 — 쓰는지, 시작과 끝, 이 시간에 울리는 것을 고릅니다(시안 WSettings).
 * @module features/settings/components/quiet-hours-tab/QuietHoursTab
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  CheckRow,
  SelectRow,
  TimeRow,
} from "@/features/settings/components/setting-row/SettingRow";
import { useQuietHours } from "@/features/settings/hooks/useQuietHours";
import { isQuietRings } from "@/features/settings/lib/quietHours";
import { QUIET_RINGS } from "@/features/settings/types/quietHours";
import { useLocale } from "@/i18n/useLocale";

import styles from "./QuietHoursTab.module.css";

/**
 * 조용한 시간 탭을 그립니다.
 * @returns {ReactNode} 조용한 시간 설정의 줄들과 설명
 */
export function QuietHoursTab(): ReactNode {
  const { strings } = useLocale();
  const view = useQuietHours();
  const labels = strings.settings.quietHours;
  const { settings } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );

  if (settings === null) {
    return (
      <div>
        {view.noticeCode === null && <p className={styles.hint}>{labels.loading}</p>}
        {notice}
      </div>
    );
  }

  const ringsOptions = QUIET_RINGS.map((rings) => ({
    value: rings,
    label: labels.ringsChoices[rings],
  }));
  const changeRings = (value: string): void => {
    if (isQuietRings(value)) {
      view.change({ rings: value });
    }
  };

  return (
    <div>
      <CheckRow
        label={labels.isEnabled}
        isChecked={settings.isEnabled}
        isDisabled={view.isSaving}
        onChange={(isEnabled) => view.change({ isEnabled })}
      />
      <TimeRow
        label={labels.start}
        value={settings.start}
        onChange={(start) => view.change({ start })}
      />
      <TimeRow label={labels.end} value={settings.end} onChange={(end) => view.change({ end })} />
      <SelectRow
        label={labels.rings}
        value={settings.rings}
        options={ringsOptions}
        isDisabled={view.isSaving}
        onChange={changeRings}
      />
      {settings.isQuietNow && (
        <p className={styles.now} role="status">
          {labels.quietNow}
        </p>
      )}
      <p className={styles.hint}>{labels.hint}</p>
      {notice}
    </div>
  );
}
