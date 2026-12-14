/**
 * @file DisplayOptionRows.tsx
 * @description 설정 창의 화면 탭 — 마크를 띄울 모니터, 판을 늘 위에 두기, 전체 화면 프로그램 위에 띄우기, 화면 캡처에 포함을 고르는 줄입니다(UI-12, UX-01). 값은 호스트 에이전트가 쥐고 있고, 바꾸면 다시 띄우지 않고 따릅니다.
 * @module features/settings/components/screen-tab/DisplayOptionRows
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  CheckRow,
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import {
  MonitorTiles,
  type MonitorTile,
} from "@/features/settings/components/screen-tab/MonitorTiles";
import type { DisplayOptionsView } from "@/features/settings/hooks/useDisplayOptions";
import { isMarkMonitor, listMarkMonitors } from "@/features/settings/lib/displayOptions";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ScreenTab.module.css";

/** 값을 볼 수 없을 때 고르는 칸에 놓는 빈 값. */
const UNKNOWN_VALUE = "";

type DisplayOptionRowProps = {
  /** 표시 창의 설정과 그것을 바꾸는 동작 */
  view: DisplayOptionsView;
};

/**
 * 마크를 띄울 모니터의 줄을 그립니다. 호스트 에이전트가 값을 알려 줄 때만 고를 수 있습니다.
 * @param {DisplayOptionRowProps} props - 표시 창의 설정과 동작
 * @returns {ReactNode} 고르는 줄. 값을 받기 전에는 그리지 않습니다.
 */
export function MarkMonitorRow({ view }: DisplayOptionRowProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.settings.screen.display;
  const { options } = view;
  if (options === null) {
    return null;
  }

  // 볼 수 없으면 "확인 안 됨" 하나만 놓습니다. 볼 수 있으면 꽂혀 있는 모니터를 번호가 적힌 그림으로 늘어놓습니다(UX-03).
  const isReady = options.availability === "ready" && options.markMonitor !== null;
  const unknownChoices: SelectOption[] = [{ value: UNKNOWN_VALUE, label: labels.unknown }];
  const tiles: MonitorTile[] = listMarkMonitors(options.monitors, options.markMonitor).map(
    ({ monitor, size }) => {
      const name = labels.markMonitors[monitor];
      if (size === null) {
        return { value: monitor, label: name, aspect: null };
      }
      const label = t("settings.screen.display.markMonitorSize", {
        name,
        width: size.width,
        height: size.height,
      });
      return { value: monitor, label, aspect: size.width / size.height };
    },
  );

  /** 고른 모니터를 저장합니다. */
  const changeMonitor = (value: string): void => {
    if (isMarkMonitor(value)) {
      view.change({ markMonitor: value });
    }
  };

  if (!isReady || options.markMonitor === null) {
    return (
      <SelectRow
        label={labels.markMonitor}
        value={UNKNOWN_VALUE}
        options={unknownChoices}
        isDisabled
        onChange={changeMonitor}
      />
    );
  }

  return (
    <MonitorTiles
      label={labels.markMonitor}
      tiles={tiles}
      value={options.markMonitor}
      onChange={changeMonitor}
    />
  );
}

/**
 * 판과 기능 창을 늘 다른 창 위에 두기의 줄을 그립니다(UX-01).
 * @param {DisplayOptionRowProps} props - 표시 창의 설정과 동작
 * @returns {ReactNode} 켜고 끄는 줄. 값을 받기 전에는 그리지 않습니다.
 */
export function PanelsOnTopRow({ view }: DisplayOptionRowProps): ReactNode {
  const { strings } = useLocale();
  const { options } = view;
  if (options === null) {
    return null;
  }
  const isReady = options.availability === "ready" && options.panelsOnTop !== null;

  return (
    <CheckRow
      label={strings.settings.screen.display.panelsOnTop}
      isChecked={options.panelsOnTop === true}
      isDisabled={!isReady}
      onChange={(isChecked) => view.change({ panelsOnTop: isChecked })}
    />
  );
}

/**
 * 전체 화면 프로그램 위에 띄우기의 줄을 그립니다.
 * @param {DisplayOptionRowProps} props - 표시 창의 설정과 동작
 * @returns {ReactNode} 켜고 끄는 줄. 값을 받기 전에는 그리지 않습니다.
 */
export function OverFullscreenRow({ view }: DisplayOptionRowProps): ReactNode {
  const { strings } = useLocale();
  const { options } = view;
  if (options === null) {
    return null;
  }
  const isReady = options.availability === "ready" && options.overFullscreen !== null;

  return (
    <CheckRow
      label={strings.settings.screen.display.overFullscreen}
      isChecked={options.overFullscreen === true}
      isDisabled={!isReady}
      onChange={(isChecked) => view.change({ overFullscreen: isChecked })}
    />
  );
}

/**
 * 화면 캡처에 포함의 줄과, 표시 창의 설정을 볼 수 없는 까닭이나 바꾸지 못한 까닭을 그립니다.
 * @param {DisplayOptionRowProps} props - 표시 창의 설정과 동작
 * @returns {ReactNode} 켜고 끄는 줄과 안내. 값을 받기 전에는 오류 안내만 그립니다.
 */
export function CaptureIncludedRow({ view }: DisplayOptionRowProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.settings.screen.display;
  const { options } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );
  if (options === null) {
    return notice;
  }
  const isReady = options.availability === "ready" && options.captureIncluded !== null;

  return (
    <>
      <CheckRow
        label={labels.captureIncluded}
        isChecked={options.captureIncluded === true}
        isDisabled={!isReady}
        onChange={(isChecked) => view.change({ captureIncluded: isChecked })}
      />
      {options.availability !== "ready" && (
        <p className={styles.hint}>{labels.unavailable[options.availability]}</p>
      )}
      {notice}
    </>
  );
}
