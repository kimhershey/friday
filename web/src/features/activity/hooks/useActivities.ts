/**
 * @file useActivities.ts
 * @description 활동 기록을 조건에 맞게 가져오고, 조건 바꾸기·더 보기·한 건 고르기를 다루는 훅입니다.
 * @module features/activity/hooks/useActivities
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { requestActivities } from "@/features/activity/services/activityClient";
import {
  DEFAULT_ACTIVITY_FILTERS,
  type Activity,
  type ActivityFilters,
  type ActivityPage,
} from "@/features/activity/types/activity";

/** 조건이 바뀐 뒤 가져오기까지 기다리는 시간(ms). 글자를 칠 때마다 묻지 않게 합니다. */
const LOAD_DELAY_MS = 250;
/** 창이 열려 있는 동안 첫 쪽을 다시 묻는 간격(ms). 방금 한 일이 보이게 합니다. */
const REFRESH_MS = 5000;

export type ActivitiesView = {
  /** 지금 거르는 조건 */
  filters: ActivityFilters;
  /** 가져온 기록과 전체 건수. 첫 답이 오기 전에는 null */
  page: ActivityPage | null;
  /** 더 가져오는 중인지 */
  isLoadingMore: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 자세히 보려고 고른 기록의 번호 */
  selectedId: string | null;
  /** 조건의 일부를 바꿉니다. */
  changeFilters: (patch: Partial<ActivityFilters>) => void;
  /** 기록 한 건을 고르거나, 고른 것을 다시 눌러 접습니다. */
  toggleSelected: (activityId: string) => void;
  /** 다음 쪽을 이어서 가져옵니다. */
  loadMore: () => Promise<void>;
};

/**
 * 앞서 가져온 기록 뒤에 새로 가져온 기록을 잇습니다. 그 사이 새 기록이 생겨 겹친 것은 뺍니다.
 * @param {readonly Activity[]} current - 앞서 가져온 기록
 * @param {readonly Activity[]} next - 새로 가져온 기록
 * @returns {Activity[]} 이은 기록
 */
function appendUnique(current: readonly Activity[], next: readonly Activity[]): Activity[] {
  const known = new Set(current.map((item) => item.id));
  return [...current, ...next.filter((item) => !known.has(item.id))];
}

/**
 * 활동 기록과 그것을 거르고 넘기는 동작을 돌려줍니다.
 * @returns {ActivitiesView} 조건, 기록, 상태, 동작
 */
export function useActivities(): ActivitiesView {
  const [filters, setFilters] = useState<ActivityFilters>(DEFAULT_ACTIVITY_FILTERS);
  const [page, setPage] = useState<ActivityPage | null>(null);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // 더 보기로 뒤쪽까지 펼쳤는지. 펼친 동안에는 첫 쪽을 다시 묻지 않습니다.
  const isExpandedRef = useRef(false);

  // 조건이 바뀌면 잠깐 기다렸다가 첫 쪽을 가져오고, 열려 있는 동안 다시 묻습니다.
  useEffect(() => {
    let isCurrent = true;
    isExpandedRef.current = false;

    const load = async (): Promise<void> => {
      const result = await requestActivities(filters, 0);
      // 그 사이 조건이 바뀌었거나 뒤쪽까지 펼쳤으면 이 답은 버립니다.
      if (!isCurrent || isExpandedRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      setPage(result.value);
    };

    const delay = window.setTimeout(() => void load(), LOAD_DELAY_MS);
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      isCurrent = false;
      window.clearTimeout(delay);
      window.clearInterval(timer);
    };
  }, [filters]);

  const changeFilters = useCallback((patch: Partial<ActivityFilters>): void => {
    setFilters((current) => ({ ...current, ...patch }));
    setSelectedId(null);
  }, []);

  const toggleSelected = useCallback((activityId: string): void => {
    setSelectedId((current) => (current === activityId ? null : activityId));
  }, []);

  const loadMore = useCallback(async (): Promise<void> => {
    if (page === null || isLoadingMore) {
      return;
    }
    isExpandedRef.current = true;
    setIsLoadingMore(true);
    const result = await requestActivities(filters, page.items.length);
    setIsLoadingMore(false);
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setNoticeCode(null);
    const { items, total } = result.value;
    setPage((current) => {
      if (current === null) {
        return result.value;
      }
      return { items: appendUnique(current.items, items), total };
    });
  }, [filters, isLoadingMore, page]);

  return {
    filters,
    page,
    isLoadingMore,
    noticeCode,
    selectedId,
    changeFilters,
    toggleSelected,
    loadMore,
  };
}
