# 사용한 오픈소스와 라이선스

직접 의존하는 것만 적습니다. 버전은 `uv.lock`과 `web/package-lock.json`에 고정되어 있습니다. 의존성을 더하거나 바꿀 때 이 목록을 함께 고칩니다.

라이선스는 설치된 패키지의 메타데이터에서 확인했습니다(2026-12-01).

## 실행에 쓰는 것

| 이름 | 쓰는 곳 | 라이선스 |
| --- | --- | --- |
| FastAPI | 백엔드 | MIT |
| Uvicorn | 백엔드 | BSD-3-Clause |
| Pydantic, pydantic-settings | 설정, 메시지와 API의 모양 | MIT |
| SQLAlchemy | DB 접근 | MIT |
| asyncpg | PostgreSQL 드라이버 | Apache-2.0 |
| Alembic | DB 마이그레이션 | MIT |
| HTTPX | 상태 점검, 추론 서버 호출 | BSD-3-Clause |
| websockets | 호스트 에이전트의 연결 | BSD-3-Clause |
| tzdata | 시간대 정보(Windows에는 따로 없음) | Apache-2.0 |
| Next.js | 웹 서버 | MIT |
| React, React DOM | 화면 | MIT |
| server-only | 서버 전용 코드 표시 | MIT |

## 개발과 검증에 쓰는 것

| 이름 | 쓰는 곳 | 라이선스 |
| --- | --- | --- |
| Ruff | 파이썬 형식과 lint | MIT |
| mypy | 파이썬 type-check | MIT |
| pytest | 파이썬 test | MIT |
| pytest-asyncio | 파이썬 비동기 test | Apache-2.0 |
| TypeScript | 웹 type-check | Apache-2.0 |
| ESLint, eslint-config-next | 웹 lint | MIT |
| Vitest | 웹 test | MIT |
| @types/node, @types/react, @types/react-dom | 타입 정의 | MIT |

## 따로 설치하는 것

| 이름 | 쓰는 곳 | 라이선스 |
| --- | --- | --- |
| PostgreSQL | 메타데이터 저장 | PostgreSQL License |
| Node.js | 웹 서버 실행 | MIT |
| Python | 파이썬 실행 단위 | PSF License |
| uv | 파이썬 의존성 관리 | MIT 또는 Apache-2.0 |

PostgreSQL, Node.js, Python, uv의 라이선스는 기억에 따른 것이라 설치 프로그램을 만드는 단계(P7)에서 원문으로 다시 확인합니다.
