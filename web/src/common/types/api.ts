/**
 * @file api.ts
 * @description 웹과 백엔드가 함께 쓰는 API 응답의 공통 타입입니다.
 * @module common/types/api
 */

/** 오류에 딸린 숫자와 짧은 글(예: 예산을 얼마나 넘는지). */
export type ApiErrorData = Readonly<Record<string, number | string>>;

/** 오류 하나. 백엔드(backend/app/schemas/errors.py)와 같습니다. */
export type ApiError = {
  /** 프로그램이 구분하는 오류 코드. 화면은 이 코드로 문구를 고릅니다. */
  code: string;
  /** 사람이 읽는 설명 */
  detail: string;
  /** 오류에 딸린 값. 없으면 생략됩니다. */
  data?: ApiErrorData;
};

/** 오류 응답의 모양. */
export type ApiErrorBody = {
  error: ApiError;
};
