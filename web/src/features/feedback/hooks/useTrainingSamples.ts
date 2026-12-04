/**
 * @file useTrainingSamples.ts
 * @description 학습 데이터 창(FW-08)의 표본과 스위치 값(모으기, 채점 모델)을 가져오고, 검토의 결정과 설정 바꾸기를 한 뒤 최신으로 맞추는 훅입니다.
 * @module features/feedback/hooks/useTrainingSamples
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestFeedbackSwitchSave,
  requestFeedbackSwitches,
  requestSampleDecision,
  requestSamples,
} from "@/features/feedback/services/sampleClient";
import type {
  DecideSample,
  FeedbackSwitches,
  SampleBoard,
  SampleCounts,
  SampleTab,
  TrainingSample,
} from "@/features/feedback/types/sample";

/** 창이 열려 있는 동안 목록을 다시 묻는 간격(ms). 대화에서 새로 남긴 평가가 보이게 합니다. */
const REFRESH_MS = 5000;

/** 탭마다 가장 나중에 가져온 표본. 탭을 오가도 앞서 본 것이 바로 보입니다. */
type ItemsByTab = Partial<Record<SampleTab, TrainingSample[]>>;

export type TrainingSamplesView = {
  /** 보고 있는 탭의 표본. 그 탭의 첫 답이 오기 전에는 null */
  items: TrainingSample[] | null;
  /** 상태마다의 수. 첫 답이 오기 전에는 null */
  counts: SampleCounts | null;
  /** 피드백을 모으는 중인지. 첫 답이 오기 전에는 null */
  isCollecting: boolean | null;
  /** 평가가 없는 답을 채점 모델로 채점하는지. 첫 답이 오기 전에는 null */
  usesJudge: boolean | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 표본에 결정을 내립니다. 받아들여졌으면 true */
  decide: DecideSample;
  /** 피드백을 모을지를 바꿉니다. */
  changeCollection: (isCollecting: boolean) => Promise<void>;
  /** 채점 모델을 쓸지를 바꿉니다. */
  changeJudge: (usesJudge: boolean) => Promise<void>;
  /** 보고 있는 탭의 표본과 수를 지금 다시 가져옵니다. */
  refresh: () => Promise<void>;
};

/**
 * 탭 하나의 표본, 상태마다의 수, 수집 설정과 그것을 바꾸는 동작을 돌려줍니다.
 * @param {SampleTab} tab - 보고 있는 탭
 * @returns {TrainingSamplesView} 표본, 수, 설정, 동작
 */
export function useTrainingSamples(tab: SampleTab): TrainingSamplesView {
  const [itemsByTab, setItemsByTab] = useState<ItemsByTab>({});
  const [counts, setCounts] = useState<SampleCounts | null>(null);
  const [switches, setSwitches] = useState<FeedbackSwitches | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 받은 목록을 물은 탭의 자리에 반영합니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const applyBoard = useCallback((asked: SampleTab, result: ApiResult<SampleBoard>): void => {
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setItemsByTab((previous) => ({ ...previous, [asked]: result.value.items }));
    setCounts(result.value.counts);
  }, []);

  /** 받은 스위치 값을 상태에 반영합니다. */
  const applySwitches = useCallback((result: ApiResult<FeedbackSwitches>): void => {
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setSwitches(result.value);
  }, []);

  const refresh = useCallback(async (): Promise<void> => {
    applyBoard(tab, await requestSamples(tab));
  }, [applyBoard, tab]);

  // 창이 열릴 때 스위치 값을 한 번 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      applySwitches(await requestFeedbackSwitches());
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [applySwitches]);

  // 탭을 열 때 그 탭의 표본을 가져오고, 열려 있는 동안 다시 묻습니다.
  useEffect(() => {
    const load = async (): Promise<void> => {
      await refresh();
    };
    void load();
    const timer = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => {
      window.clearInterval(timer);
    };
  }, [refresh]);

  const decide = useCallback<DecideSample>(
    async (sampleId, decision) => {
      const result = await requestSampleDecision(sampleId, decision);
      if (isMountedRef.current) {
        setNoticeCode(result.ok ? null : result.code);
      }
      await refresh();
      return result.ok;
    },
    [refresh],
  );

  /** 스위치 하나를 바꾸고, 바뀐 뒤의 값을 상태에 반영합니다. */
  const changeSwitches = useCallback(
    async (change: Partial<FeedbackSwitches>): Promise<void> => {
      const result = await requestFeedbackSwitchSave(change);
      if (isMountedRef.current) {
        setNoticeCode(result.ok ? null : result.code);
      }
      applySwitches(result);
    },
    [applySwitches],
  );

  const changeCollection = useCallback(
    (next: boolean): Promise<void> => changeSwitches({ isCollecting: next }),
    [changeSwitches],
  );

  const changeJudge = useCallback(
    (next: boolean): Promise<void> => changeSwitches({ usesJudge: next }),
    [changeSwitches],
  );

  const items = itemsByTab[tab] ?? null;
  return {
    items,
    counts,
    isCollecting: switches?.isCollecting ?? null,
    usesJudge: switches?.usesJudge ?? null,
    noticeCode,
    decide,
    changeCollection,
    changeJudge,
    refresh,
  };
}
