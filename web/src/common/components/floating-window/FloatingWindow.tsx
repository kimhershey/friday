/**
 * @file FloatingWindow.tsx
 * @description 주 화면 위에 떠 있는 창의 틀 — 제목 줄을 끌어 옮기고, 메뉴로 돌아가거나 닫습니다(UI-19). Esc로도 닫습니다.
 * @module common/components/floating-window/FloatingWindow
 *
 * 메뉴 창과 기능 창이 함께 씁니다. 바탕의 불투명도는 테마 토큰(--frd-window-alpha)을 따르므로,
 * 밝은 테마에서는 뒤가 비쳐 화면 위에 떠 있는 것처럼 보입니다. 열리면 포커스를 받고, 닫히면 창을 연 단추로
 * 포커스를 되돌립니다.
 *
 * 판마다 따로 띄운 작은 창 안에서는(UX-01~03) 창 전체를 차지하고, 제목 줄을 잡아 끄는 일과 자리를 기억하는 일을
 * 창을 띄운 쪽에 맡깁니다. 화살표 키로 옮기는 것도 창을 띄운 쪽에 시킵니다.
 */

"use client";

import { useRef, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";

import { Icon } from "@/common/components/icon/Icon";
import { useIsHostedWindow } from "@/common/components/hosted-frame/HostedWindowContext";
import {
  nudgeStepOf,
  useWindowDrag,
  type WindowDragOptions,
} from "@/common/hooks/useWindowDrag";
import { readHostWindow } from "@/common/lib/hostWindow";
import { useWindowFocus } from "@/common/hooks/useWindowFocus";

import styles from "./FloatingWindow.module.css";

export type FloatingWindowLabels = {
  /** 옮기기 단추의 설명(끌거나 화살표 키로 옮긴다는 안내) */
  move: string;
  /** 메뉴로 돌아가는 단추의 글 */
  menu: string;
  /** 닫기 단추의 글 */
  close: string;
};

type FloatingWindowProps = {
  /** 제목 요소의 id */
  titleId: string;
  title: string;
  labels: FloatingWindowLabels;
  /** 내용에 맞춰 높이를 정할지. 아니면 화면 높이에 맞춘 정해진 높이를 씁니다. */
  isAutoHeight?: boolean;
  /** 메뉴로 돌아갑니다. 없으면 메뉴 단추를 그리지 않습니다. */
  onOpenMenu?: () => void;
  /** 기억해 둔 자리와, 옮긴 자리를 기억하는 동작(UI-17). 없으면 늘 처음 자리에 뜹니다. */
  placement?: WindowDragOptions;
  onClose: () => void;
  children: ReactNode;
};

/**
 * 옮기기 단추의 그림(점 여섯 개)을 그립니다.
 * @returns {ReactNode} 점 여섯 개
 */
function GripIcon(): ReactNode {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="5" cy="3" r="1.4" fill="currentColor" />
      <circle cx="11" cy="3" r="1.4" fill="currentColor" />
      <circle cx="5" cy="8" r="1.4" fill="currentColor" />
      <circle cx="11" cy="8" r="1.4" fill="currentColor" />
      <circle cx="5" cy="13" r="1.4" fill="currentColor" />
      <circle cx="11" cy="13" r="1.4" fill="currentColor" />
    </svg>
  );
}

/**
 * 떠 있는 창을 그립니다.
 * @param {FloatingWindowProps} props - 제목, 단추의 글, 닫기와 메뉴 처리기, 기억해 둔 자리, 내용
 * @returns {ReactNode} 떠 있는 창
 */
export function FloatingWindow({
  titleId,
  title,
  labels,
  isAutoHeight = false,
  onOpenMenu,
  placement: saved,
  onClose,
  children,
}: FloatingWindowProps): ReactNode {
  const windowRef = useRef<HTMLElement>(null);
  const isHosted = useIsHostedWindow();
  // 따로 띄운 창 안에서는 이 화면이 자리를 잡지 않습니다. 창을 띄운 쪽이 창을 통째로 옮깁니다.
  const { position, titleBarHandlers, onHandleKeyDown } = useWindowDrag(
    windowRef,
    isHosted ? undefined : saved,
  );
  useWindowFocus(windowRef, onClose);

  /** 따로 띄운 창 안에서 화살표 키를 누르면, 창을 띄운 쪽에 창을 옮겨 달라고 합니다. */
  const nudgeHostWindow = (event: KeyboardEvent<HTMLElement>): void => {
    const step = nudgeStepOf(event.key);
    if (step === null) {
      return;
    }
    event.preventDefault();
    readHostWindow(window)?.nudge(step[0], step[1]);
  };

  // 끌어 옮긴 뒤에는 그 자리를 쓰고, 그 전에는 스타일의 처음 자리(오른쪽)를 씁니다.
  const hasOwnPlace = !isHosted && position !== null;
  const placement: CSSProperties | undefined = hasOwnPlace
    ? { left: position.x, top: position.y, right: "auto" }
    : undefined;
  const classNames = [styles.window];
  if (isAutoHeight) {
    classNames.push(styles.autoHeight);
  }
  if (isHosted) {
    classNames.push(styles.hosted);
  }
  const className = classNames.join(" ");
  const barHandlers = isHosted ? {} : titleBarHandlers;

  return (
    <section
      ref={windowRef}
      className={className}
      style={placement}
      aria-labelledby={titleId}
      tabIndex={-1}
      data-solid
    >
      <div className={styles.titleBar} data-window-drag {...barHandlers}>
        <button
          type="button"
          className={styles.grip}
          data-drag-handle
          aria-label={labels.move}
          onKeyDown={isHosted ? nudgeHostWindow : onHandleKeyDown}
        >
          <GripIcon />
        </button>
        <h2 id={titleId} className={styles.title}>
          {title}
        </h2>
        {onOpenMenu !== undefined && (
          <button type="button" className={styles.barButton} onClick={onOpenMenu}>
            <Icon name="grid" size={15} />
            {labels.menu}
          </button>
        )}
        <button
          type="button"
          className={styles.closeButton}
          aria-label={labels.close}
          title={labels.close}
          onClick={onClose}
        >
          <Icon name="close" size={16} />
        </button>
      </div>
      <div className={styles.body}>{children}</div>
    </section>
  );
}
