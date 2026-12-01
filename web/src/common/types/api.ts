/**
 * @file api.ts
 * @description 웹과 백엔드가 함께 쓰는 API 응답의 공통 타입입니다.
 * @module common/types/api
 */

/** 오류 응답의 모양. 백엔드(backend/app/schemas/errors.py)와 같습니다. */
export type ApiErrorBody = {
  error: {
    /** 프로그램이 구분하는 오류 코드 */
    code: string;
    /** 사람이 읽는 설명 */
    detail: string;
  };
};
