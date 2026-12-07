/**
 * @file ThemeProvider.tsx
 * @description 설정에서 고른 테마, 움직임 줄이기, 막의 투명도를 화면 전체에 입히고, 바꾸는 함수를 내려 줍니다(UI-12, UI-20).
 * @module common/theme/ThemeProvider
 *
 * 테마는 <html>의 data-theme 속성으로 입힙니다. "운영체제를 따름"을 고르면 운영체제의 밝기 설정이
 * 바뀔 때도 따라 바뀝니다. 움직임은 data-motion 속성으로 입히고 같은 식으로 운영체제를 따릅니다.
 * 막의 투명도는 <html>의 CSS 변수로 입혀 토큰의 처음 값을 덮습니다.
 * 저장은 설정 기능이 맡습니다.
 */

"use client";

import { createContext, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  MOTION_ATTRIBUTE,
  PREFERS_REDUCED_MOTION_QUERY,
  resolveMotion,
  type MotionChoice,
  type MotionId,
} from "@/common/theme/motion";
import {
  PREFERS_LIGHT_QUERY,
  resolveTheme,
  THEME_ATTRIBUTE,
  type ThemeChoice,
} from "@/common/theme/themes";
import {
  toVeilAlpha,
  VEIL_ALPHA_PROPERTIES,
  VEIL_MODES,
  type VeilTransparency,
} from "@/common/theme/veil";

export type ThemeContextValue = {
  /** 설정에서 고른 테마 */
  choice: ThemeChoice;
  /** 고른 테마를 바꿉니다. */
  setChoice: (choice: ThemeChoice) => void;
  /** 설정에서 고른 움직임 줄이기 */
  motionChoice: MotionChoice;
  /** 지금 화면에 입힌 움직임. 운영체제를 따를 때는 그 설정에 맞춘 값입니다. */
  motion: MotionId;
  /** 고른 움직임 줄이기를 바꿉니다. */
  setMotionChoice: (choice: MotionChoice) => void;
  /** 화면 모드마다의 막의 투명도(퍼센트) */
  veil: VeilTransparency;
  /** 막의 투명도를 바꿉니다. */
  setVeil: (veil: VeilTransparency) => void;
};

export const ThemeContext = createContext<ThemeContextValue | null>(null);

type ThemeProviderProps = {
  /** 서버가 읽어 온 처음 테마 */
  initialChoice: ThemeChoice;
  /** 서버가 읽어 온 처음 움직임 줄이기 */
  initialMotionChoice: MotionChoice;
  /** 서버가 읽어 온 처음 막의 투명도 */
  initialVeil: VeilTransparency;
  children: ReactNode;
};

/**
 * 고른 테마를 문서에 입히고 하위 컴포넌트에 내려 줍니다.
 * @param {ThemeProviderProps} props - 처음 테마와 하위 컴포넌트
 * @returns {ReactNode} 테마를 쓸 수 있게 감싼 하위 컴포넌트
 */
export function ThemeProvider({
  initialChoice,
  initialMotionChoice,
  initialVeil,
  children,
}: ThemeProviderProps): ReactNode {
  const [choice, setChoice] = useState<ThemeChoice>(initialChoice);
  const [motionChoice, setMotionChoice] = useState<MotionChoice>(initialMotionChoice);
  // 운영체제의 설정은 브라우저에서만 알 수 있어, 처음에는 줄이지 않는 것으로 두고 붙은 뒤에 맞춥니다.
  const [motion, setMotion] = useState<MotionId>(resolveMotion(initialMotionChoice, false));
  const [veil, setVeil] = useState<VeilTransparency>(initialVeil);

  // 고른 테마를 문서에 입히고, 운영체제를 따르는 동안에는 그 설정이 바뀌는 것도 듣습니다.
  useEffect(() => {
    const media = window.matchMedia(PREFERS_LIGHT_QUERY);
    const apply = (): void => {
      const theme = resolveTheme(choice, media.matches);
      document.documentElement.setAttribute(THEME_ATTRIBUTE, theme);
    };

    apply();
    if (choice !== "os") {
      return undefined;
    }
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [choice]);

  // 고른 움직임을 문서에 입히고, 운영체제를 따르는 동안에는 그 설정이 바뀌는 것도 듣습니다.
  useEffect(() => {
    const media = window.matchMedia(PREFERS_REDUCED_MOTION_QUERY);
    const apply = (): void => {
      const resolved = resolveMotion(motionChoice, media.matches);
      document.documentElement.setAttribute(MOTION_ATTRIBUTE, resolved);
      setMotion(resolved);
    };

    apply();
    if (motionChoice !== "os") {
      return undefined;
    }
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [motionChoice]);

  // 고른 막의 투명도를 문서에 입힙니다. 막을 그리는 화면(주 화면, 상태 표시 화면)이 이 값을 읽습니다.
  useEffect(() => {
    for (const mode of VEIL_MODES) {
      const alpha = toVeilAlpha(veil[mode]);
      document.documentElement.style.setProperty(VEIL_ALPHA_PROPERTIES[mode], alpha);
    }
  }, [veil]);

  const value = useMemo<ThemeContextValue>(
    () => ({ choice, setChoice, motionChoice, motion, setMotionChoice, veil, setVeil }),
    [choice, motionChoice, motion, veil],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}
