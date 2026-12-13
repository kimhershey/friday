/**
 * @file useWindowFocus.ts
 * @description 떠 있는 창을 열면 포커스를 창으로 옮기고, Esc로 닫고, 닫으면 창을 연 자리로 포커스를 되돌리는 훅입니다.
 * @module common/hooks/useWindowFocus
 */

"use client";

import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";

import { chooseEscapeAction, isTextField, type EscapeTarget } from "@/common/lib/escapeKey";

/**
 * 요소에서 Esc 규칙이 보는 값만 옮겨 적습니다.
 * @param {Element} element - 살펴볼 요소
 * @param {HTMLElement | null} windowElement - 열려 있는 창
 * @returns {EscapeTarget} Esc를 누른 자리
 */
function describeElement(element: Element, windowElement: HTMLElement | null): EscapeTarget {
  return {
    tagName: element.tagName,
    inputType: element instanceof HTMLInputElement ? element.type : null,
    isContentEditable: element instanceof HTMLElement && element.isContentEditable,
    isInsideWindow: windowElement !== null && windowElement.contains(element),
  };
}

/**
 * 창이 열려 있는 동안 포커스와 Esc를 맡습니다.
 * @param {RefObject<HTMLElement | null>} windowRef - 열린 창. 포커스를 받을 수 있어야 합니다(tabIndex -1).
 * @param {() => void} onClose - 창을 닫는 함수
 * @returns {void}
 */
export function useWindowFocus(windowRef: RefObject<HTMLElement | null>, onClose: () => void): void {
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  // 열면 창으로 포커스를 옮기고, 닫으면 창을 연 자리로 되돌립니다. 창이 화면에서 빠지기 전에 되돌려야
  // 포커스가 창 안에 있었는지 알 수 있어 layout 효과를 씁니다.
  useLayoutEffect(() => {
    const windowElement = windowRef.current;
    const active = document.activeElement;
    const opener = active instanceof HTMLElement && active !== document.body ? active : null;
    // 말로 창을 열었을 때 사용자가 다른 칸에 글을 적는 중이면 포커스를 빼앗지 않습니다.
    const isTyping = opener !== null && isTextField(describeElement(opener, null));
    if (windowElement !== null && !isTyping) {
      windowElement.focus({ preventScroll: true });
    }

    return () => {
      const current = document.activeElement;
      const wasInWindow = windowElement !== null && windowElement.contains(current);
      const isLost = current === null || current === document.body;
      const canReturn = opener !== null && opener.isConnected;
      // 사용자가 그사이 다른 곳으로 옮겨 간 포커스는 건드리지 않습니다.
      if (canReturn && (wasInWindow || isLost)) {
        opener.focus({ preventScroll: true });
      }
    };
  }, [windowRef]);

  // Esc: 다른 처리기가 이미 쓴 키(단축키를 받아 적는 칸 등)와 한글 조합을 끝내는 키는 넘깁니다.
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent): void => {
      const hasModifier = event.ctrlKey || event.altKey || event.shiftKey || event.metaKey;
      const isPlainEscape = event.key === "Escape" && !hasModifier;
      if (!isPlainEscape || event.defaultPrevented || event.isComposing) {
        return;
      }
      const windowElement = windowRef.current;
      const target = event.target instanceof Element ? event.target : document.body;
      const action = chooseEscapeAction(describeElement(target, windowElement));
      if (action === "ignore") {
        return;
      }
      event.preventDefault();
      if (action === "leave_field") {
        windowElement?.focus({ preventScroll: true });
        return;
      }
      onCloseRef.current();
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [windowRef]);
}
