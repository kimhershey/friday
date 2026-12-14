/**
 * @file ScreenTab.tsx
 * @description 설정 창의 화면 탭 — 테마(UI-20), 시작할 때의 모드, 모드별 막의 투명도와 마크를 띄울 모니터(UI-12), 보조 모니터에 띄울 것(UI-11), 눈으로 봐야 할 내용이 생기면 할 일, 전체 화면 프로그램 위에 띄우기, 움직임 줄이기, 화면 캡처에 포함을 고르고, 옮긴 창을 처음 자리로 되돌립니다(UI-17, 시안 WSettings).
 * @module features/settings/components/screen-tab/ScreenTab
 */

"use client";

import type { ReactNode } from "react";

import { isMotionChoice, MOTION_CHOICES, type MotionChoice } from "@/common/theme/motion";
import { isThemeChoice, THEME_CHOICES, type ThemeChoice } from "@/common/theme/themes";
import { PANEL_OPACITY_MAX, PANEL_OPACITY_MIN } from "@/common/theme/panelOpacity";
import { VEIL_MODES, VEIL_TRANSPARENCY_MAX, VEIL_TRANSPARENCY_MIN } from "@/common/theme/veil";
import type { StartupView } from "@/features/first-run/hooks/useStartup";
import { pickLabel } from "@/common/lib/pickLabel";
import type { WindowPlacesControl } from "@/features/hud/types/windowPositions";
import {
  ActionRow,
  RangeRow,
  SelectRow,
} from "@/features/settings/components/setting-row/SettingRow";
import { useDisplayOptions } from "@/features/settings/hooks/useDisplayOptions";
import { useVisualContent } from "@/features/settings/hooks/useVisualContent";
import { isVisualContentAction } from "@/features/settings/lib/visualContent";
import { VISUAL_CONTENT_ACTIONS } from "@/features/settings/types/visualContent";
import type { PanelOpacityControl } from "@/features/settings/types/panelOpacity";
import type { VeilControl } from "@/features/settings/types/veil";
import {
  SCREEN_MODES,
  SECONDARY_VIEWS,
  type SecondaryViewControl,
} from "@/features/voice-status/types/voiceStatus";
import { useLocale } from "@/i18n/useLocale";

import {
  CaptureIncludedRow,
  MarkMonitorRow,
  OverFullscreenRow,
  PanelsOnTopRow,
} from "./DisplayOptionRows";
import styles from "./ScreenTab.module.css";

type ScreenTabProps = {
  /** 지금 고른 테마 */
  theme: ThemeChoice;
  /** 지금 고른 움직임 줄이기 */
  motion: MotionChoice;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 테마를 골랐을 때 */
  onChangeTheme: (theme: ThemeChoice) => void;
  /** 움직임 줄이기를 골랐을 때 */
  onChangeMotion: (motion: MotionChoice) => void;
  /** 시작할 때의 모드와 바꾸는 동작 */
  startup: StartupView;
  /** 모드별 막의 투명도와 바꾸는 동작 */
  veil: VeilControl;
  /** 판의 바탕 진하기와 바꾸는 동작 */
  panelOpacity: PanelOpacityControl;
  /** 보조 모니터에 띄울 것과 그것을 바꾸는 동작 */
  secondary: SecondaryViewControl;
  /** 옮긴 창을 처음 자리로 되돌리는 동작 */
  windowPlaces: WindowPlacesControl;
};

/**
 * 화면 탭을 그립니다.
 * @param {ScreenTabProps} props - 고른 값, 상태, 고르는 함수
 * @returns {ReactNode} 시안의 순서대로 놓은 줄: 테마, 시작할 때의 모드, 막의 투명도 둘, 판의 바탕 진하기, 마크를 띄울 모니터, 보조 모니터에 띄울 것, 눈으로 봐야 할 내용이 생기면, 전체 화면 프로그램 위에 띄우기, 움직임 줄이기, 화면 캡처에 포함, 옮긴 창의 자리, 그리고 기다리는 동안의 안내
 */
export function ScreenTab({
  theme,
  motion,
  isSaving,
  onChangeTheme,
  onChangeMotion,
  startup,
  veil,
  panelOpacity,
  secondary,
  windowPlaces,
}: ScreenTabProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.settings.screen;
  const notices = strings.settings.quietHours.notices;
  // 표시 창의 설정은 호스트 에이전트가 쥐고 있어, 이 탭이 열려 있는 동안에만 묻습니다.
  const displayOptions = useDisplayOptions();
  const visualContent = useVisualContent();
  const visualContentOptions = VISUAL_CONTENT_ACTIONS.map((action) => ({
    value: action,
    label: labels.visualContentActions[action],
  }));
  const themeOptions = THEME_CHOICES.map((choice) => ({
    value: choice,
    label: labels.themes[choice],
  }));
  const motionOptions = MOTION_CHOICES.map((choice) => ({
    value: choice,
    label: labels.motions[choice],
  }));

  const modeOptions = SCREEN_MODES.map((mode) => ({
    value: mode,
    label: strings.firstRun.startup.modes[mode],
  }));
  const startMode = startup.status?.startMode ?? null;
  const secondaryOptions = SECONDARY_VIEWS.map((view) => ({
    value: view,
    label: labels.secondaryViews[view],
  }));

  const veilRange = { min: VEIL_TRANSPARENCY_MIN, max: VEIL_TRANSPARENCY_MAX };
  const panelOpacityRange = { min: PANEL_OPACITY_MIN, max: PANEL_OPACITY_MAX };

  const changeTheme = (value: string): void => {
    if (isThemeChoice(value)) {
      onChangeTheme(value);
    }
  };
  const changeMotion = (value: string): void => {
    if (isMotionChoice(value)) {
      onChangeMotion(value);
    }
  };

  /** 시작할 때의 모드를 바꿉니다. 고르는 칸에는 아는 모드만 있습니다. */
  const changeStartMode = (value: string): void => {
    const mode = SCREEN_MODES.find((candidate) => candidate === value);
    if (mode !== undefined) {
      startup.save({ startMode: mode });
    }
  };

  /** 보조 모니터에 띄울 것을 바꿉니다. 고르는 칸에는 아는 값만 있습니다. */
  const changeSecondaryView = (value: string): void => {
    const view = SECONDARY_VIEWS.find((candidate) => candidate === value);
    if (view !== undefined) {
      secondary.change(view);
    }
  };

  /** 눈으로 봐야 할 내용이 생겼을 때 할 일을 바꿉니다. 고르는 칸에는 아는 값만 있습니다. */
  const changeVisualContent = (value: string): void => {
    if (isVisualContentAction(value)) {
      visualContent.change(value);
    }
  };

  return (
    <>
      <SelectRow
        label={labels.theme}
        value={theme}
        options={themeOptions}
        isDisabled={isSaving}
        onChange={changeTheme}
      />
      {startMode !== null && (
        <SelectRow
          label={labels.startMode}
          value={startMode}
          options={modeOptions}
          isDisabled={startup.isSaving}
          onChange={changeStartMode}
        />
      )}
      {VEIL_MODES.map((mode) => (
        <RangeRow
          key={mode}
          label={labels.veils[mode]}
          valueText={t("settings.screen.veilPercent", { value: veil.value[mode] })}
          value={veil.value[mode]}
          range={veilRange}
          onPreview={(percent) => veil.preview(mode, percent)}
          onCommit={(percent) => veil.commit(mode, percent)}
        />
      ))}
      <RangeRow
        label={labels.panelOpacity}
        valueText={t("settings.screen.veilPercent", { value: panelOpacity.value })}
        value={panelOpacity.value}
        range={panelOpacityRange}
        onPreview={panelOpacity.preview}
        onCommit={panelOpacity.commit}
      />
      <MarkMonitorRow view={displayOptions} />
      {secondary.view !== null && (
        <SelectRow
          label={labels.secondaryView}
          value={secondary.view}
          options={secondaryOptions}
          isDisabled={false}
          onChange={changeSecondaryView}
        />
      )}
      {visualContent.action !== null && (
        <SelectRow
          label={labels.visualContent}
          value={visualContent.action}
          options={visualContentOptions}
          isDisabled={false}
          onChange={changeVisualContent}
        />
      )}
      {visualContent.noticeCode !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(notices, visualContent.noticeCode, notices.fallback)}
        </p>
      )}
      <PanelsOnTopRow view={displayOptions} />
      <OverFullscreenRow view={displayOptions} />
      <SelectRow
        label={labels.motion}
        value={motion}
        options={motionOptions}
        isDisabled={isSaving}
        onChange={changeMotion}
      />
      <CaptureIncludedRow view={displayOptions} />
      <ActionRow
        label={labels.windowPlaces}
        hint={labels.windowPlacesHint}
        action={labels.resetWindowPlaces}
        isDisabled={!windowPlaces.hasMoved || windowPlaces.isResetting}
        onAction={windowPlaces.reset}
      />
      {windowPlaces.noticeCode !== null && (
        <p className={styles.problem} role="alert">
          {pickLabel(notices, windowPlaces.noticeCode, notices.fallback)}
        </p>
      )}
      <p className={styles.hint}>{labels.standbyHint}</p>
    </>
  );
}
