/**
 * @file solidRegions.ts
 * @description 프라이데이 화면에서 입력을 받는 자리(판, 기능 창, 단추)를 재어, 창을 띄운 쪽에 알릴 꼴로 다듬습니다(UI-15).
 * @module common/lib/solidRegions
 *
 * 호스트 에이전트의 창은 주 모니터를 덮지만, 판 밖의 클릭은 아래 창으로 넘깁니다. 어디가 판인지는 화면만 알기에
 * 화면이 사각형의 목록으로 알립니다. 길이는 화면의 길이 단위(CSS 화소)이고, 창을 띄운 쪽이 배율을 곱합니다.
 */

/** 입력을 받는 자리의 뿌리에 붙이는 표시. 그 안의 것은 모두 이 자리에 든 것으로 봅니다. */
export const SOLID_ATTRIBUTE = "data-solid";

const SOLID_ROOT_SELECTOR = `[${SOLID_ATTRIBUTE}]`;

/** 표시가 없어도 입력을 받는 자리로 보는 요소. 표시를 빠뜨린 단추가 눌리지 않는 일을 막습니다. */
const INTERACTIVE_SELECTOR =
  'button, a[href], input, textarea, select, summary, [role="button"], [role="tab"], [contenteditable="true"]';

const SOLID_SELECTOR = `${SOLID_ROOT_SELECTOR}, ${INTERACTIVE_SELECTOR}`;

/** 한 번에 알리는 사각형의 수. 호스트 에이전트가 받는 수(agent/status/solid_regions.py)보다 적어야 합니다. */
export const MAX_SOLID_RECTS = 200;

/** 입력을 받는 자리 하나: 왼쪽, 위, 너비, 높이(CSS 화소). */
export type SolidRect = readonly [left: number, top: number, width: number, height: number];

/** 창을 띄운 쪽에 알리는 내용. */
export type SolidReport = {
  /** 화면의 길이 단위 하나가 실제 화소 몇 개인지 */
  scale: number;
  /** 입력을 받는 자리들 */
  rects: SolidRect[];
};

/** 창을 띄운 쪽이 내놓은, 입력을 받는 자리를 알리는 함수. */
export type SolidRegionSink = (report: SolidReport) => Promise<unknown>;

type Size = { width: number; height: number };

type Box = { left: number; top: number; width: number; height: number };

/** 자리를 잴 수 있는 요소. 문서의 요소가 이 모양입니다. */
export type MeasurableElement = {
  getBoundingClientRect: () => Box;
  closest: (selector: string) => unknown;
  parentElement: MeasurableElement | null;
  checkVisibility?: (options?: { visibilityProperty?: boolean }) => boolean;
};

/** 요소를 찾을 수 있는 뿌리. 문서가 이 모양입니다. */
export type SolidRoot = {
  querySelectorAll: (selector: string) => Iterable<MeasurableElement>;
};

/**
 * 한 사각형이 다른 사각형 안에 온전히 들어 있는지 봅니다.
 * @param {SolidRect} inner - 안쪽일 수 있는 사각형
 * @param {SolidRect} outer - 바깥쪽일 수 있는 사각형
 * @returns {boolean} 온전히 들어 있으면 true
 */
function isInside(inner: SolidRect, outer: SolidRect): boolean {
  const [left, top, width, height] = inner;
  const [outerLeft, outerTop, outerWidth, outerHeight] = outer;
  const isWithinWidth = left >= outerLeft && left + width <= outerLeft + outerWidth;
  const isWithinHeight = top >= outerTop && top + height <= outerTop + outerHeight;
  return isWithinWidth && isWithinHeight;
}

/**
 * 잰 사각형을 화면 안으로 자르고 정수로 맞춥니다.
 * @param {Box} box - 요소의 자리
 * @param {Size} viewport - 화면의 크기
 * @returns {SolidRect | null} 다듬은 사각형. 화면 밖이거나 넓이가 없으면 null
 */
function clipToViewport(box: Box, viewport: Size): SolidRect | null {
  const left = Math.max(0, Math.floor(box.left));
  const top = Math.max(0, Math.floor(box.top));
  const right = Math.min(viewport.width, Math.ceil(box.left + box.width));
  const bottom = Math.min(viewport.height, Math.ceil(box.top + box.height));
  if (right <= left || bottom <= top) {
    return null;
  }
  return [left, top, right - left, bottom - top];
}

/**
 * 잰 사각형들을 알릴 꼴로 다듬습니다. 화면 안으로 자르고, 다른 사각형 안에 든 것과 같은 것을 빼고, 늘 같은 순서로 둡니다.
 * @param {readonly Box[]} boxes - 요소마다 잰 자리
 * @param {Size} viewport - 화면의 크기
 * @returns {SolidRect[]} 다듬은 사각형. 많으면 넓은 것부터 `MAX_SOLID_RECTS`개만 남깁니다.
 */
export function tidySolidRects(boxes: readonly Box[], viewport: Size): SolidRect[] {
  // 1) 화면 안으로 자르고, 넓은 것부터 봅니다.
  const clipped: SolidRect[] = [];
  for (const box of boxes) {
    const rect = clipToViewport(box, viewport);
    if (rect !== null) {
      clipped.push(rect);
    }
  }
  clipped.sort((first, second) => second[2] * second[3] - first[2] * first[3]);

  // 2) 이미 고른 사각형 안에 든 것은 뺍니다. 같은 사각형도 여기서 빠집니다.
  const kept: SolidRect[] = [];
  for (const rect of clipped) {
    const isCovered = kept.some((other) => isInside(rect, other));
    if (!isCovered && kept.length < MAX_SOLID_RECTS) {
      kept.push(rect);
    }
  }

  // 3) 앞서 알린 것과 견줄 수 있게 자리의 순서로 둡니다.
  return kept.sort(
    (first, second) =>
      first[1] - second[1] || first[0] - second[0] || first[2] - second[2] || first[3] - second[3],
  );
}

/**
 * 요소가 화면에 그려지는지 봅니다. 물어볼 수 없는 브라우저에서는 그려지는 것으로 봅니다.
 * @param {MeasurableElement} element - 요소
 * @returns {boolean} 그려지면 true
 */
function isRendered(element: MeasurableElement): boolean {
  if (typeof element.checkVisibility !== "function") {
    return true;
  }
  return element.checkVisibility({ visibilityProperty: true });
}

/**
 * 화면에서 입력을 받는 자리를 잽니다.
 * @param {SolidRoot} root - 찾을 뿌리(문서)
 * @param {Size} viewport - 화면의 크기
 * @returns {SolidRect[]} 입력을 받는 자리들
 */
export function measureSolidRects(root: SolidRoot, viewport: Size): SolidRect[] {
  const boxes: Box[] = [];
  for (const element of root.querySelectorAll(SOLID_SELECTOR)) {
    // 표시가 붙은 뿌리 안에 든 것은 그 뿌리가 대신합니다. 굴러서 판 밖으로 나간 단추가 자리를 차지하지 않게 합니다.
    const isCoveredByRoot = element.parentElement?.closest(SOLID_ROOT_SELECTOR) != null;
    if (isCoveredByRoot || !isRendered(element)) {
      continue;
    }
    boxes.push(element.getBoundingClientRect());
  }
  return tidySolidRects(boxes, viewport);
}

/**
 * 알릴 내용을 견줄 수 있는 글로 바꿉니다. 앞서 알린 것과 같으면 다시 알리지 않는 데 씁니다.
 * @param {SolidReport} report - 알릴 내용
 * @returns {string} 내용이 같으면 같은 글
 */
export function solidReportKey(report: SolidReport): string {
  return `${report.scale}:${report.rects.map((rect) => rect.join(",")).join(";")}`;
}

/**
 * 창을 띄운 쪽이 내놓은 알리는 함수를 찾습니다. 브라우저로 연 화면에는 없습니다.
 * @param {unknown} host - 화면의 window
 * @returns {SolidRegionSink | null} 알리는 함수. 없으면 null
 */
export function readSolidRegionSink(host: unknown): SolidRegionSink | null {
  if (typeof host !== "object" || host === null) {
    return null;
  }
  const bridge = (host as { pywebview?: unknown }).pywebview;
  if (typeof bridge !== "object" || bridge === null) {
    return null;
  }
  const api = (bridge as { api?: unknown }).api;
  if (typeof api !== "object" || api === null) {
    return null;
  }
  const send = (api as { set_solid_regions?: unknown }).set_solid_regions;
  if (typeof send !== "function") {
    return null;
  }
  return async (report) => (send as (payload: SolidReport) => unknown).call(api, report);
}
