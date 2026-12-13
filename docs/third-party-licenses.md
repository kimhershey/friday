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
| Playwright for Python | 웹 검색과 페이지 읽기에서 설치된 Chrome 제어 | Apache-2.0 |
| MCP Python SDK(`mcp`) | 백엔드가 이 PC의 MCP 서버 프로세스에 표준 입출력으로 붙음. 시험용 서버에도 씀 | MIT |
| psutil | 호스트 에이전트가 PC의 상태(CPU, 메모리, 디스크, 네트워크, 프로그램)를 읽음 | BSD-3-Clause |
| Send2Trash | 호스트 에이전트가 파일과 폴더를 휴지통으로 옮김 | BSD-3-Clause |
| pycaw, comtypes | 호스트 에이전트가 Windows의 음량과 음소거를 읽고 바꿈(Windows에서만 설치) | MIT |
| sounddevice | 호스트 에이전트가 마이크와 스피커를 엶(PortAudio) | MIT |
| livekit(Python SDK) | 호스트 에이전트의 반향 제거. 꾸러미에 든 WebRTC의 소리 처리 모듈(AEC3)만 쓰고 통화 기능과 서버 연결은 쓰지 않음. aiofiles, types-protobuf가 함께 설치됨 | Apache-2.0(WebRTC는 BSD-3-Clause) |
| faster-whisper | 음성 인식 서버와 호출어 감지가 말을 받아 적음 | MIT |
| ONNX Runtime | 호스트 에이전트의 말소리 감지 모델을 돌림 | MIT |
| NumPy | 소리 표본과 화면 그림의 계산 | BSD-3-Clause 외(패키지에 함께 든 것 포함) |
| jsonschema | 모델이 도구에 넘긴 인자의 검사 | MIT |
| Pillow | 호스트 에이전트가 트레이 아이콘의 그림을 그리고, 그림 파일을 읽어 줄임 | MIT-CMU |
| pypdfium2 | 호스트 에이전트가 PDF의 쪽을 그림으로 그리고 글 층을 꺼냄. 꾸러미에 PDFium이 함께 듦 | Apache-2.0 또는 BSD-3-Clause(PDFium은 BSD-3-Clause와 Apache-2.0, 함께 든 다른 라이브러리는 꾸러미의 LICENSES에 있음) |
| pystray | 호스트 에이전트가 Windows의 시스템 트레이에 아이콘과 메뉴를 띄움(Windows에서만 설치). 고치지 않고 설치해서만 씀 | LGPL-3.0 |
| pywebview | Windows에서만 설치. 표시 창 프로세스는 pywebview의 창은 쓰지 않고, 그 안에 든 WebView2의 .NET 어셈블리(Microsoft.Web.WebView2.Core, WebView2Loader)와 pythonnet만 써서 Windows에 든 WebView2 런타임을 직접 합성해 그림 | BSD-3-Clause |
| pythonnet, clr-loader, bottle, proxy_tools | pywebview가 Windows에서 함께 설치하는 것. 표시 창은 이 가운데 pythonnet으로 .NET을 부름 | MIT |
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

## 방식을 따른 것

코드를 그대로 가져오지 않고 방식을 따라 다시 쓴 것입니다. 패키지로 설치하지 않습니다.

| 이름 | 따른 곳 | 라이선스 |
| --- | --- | --- |
| OpenJarvis 1.0.4 | 장기 기억(`harness/context/memory.py`, 백엔드의 기억 서비스와 저장소): 턴에서 사실을 뽑는 방식, 같은 글과 신뢰 구분의 규칙, 최근 기억부터 예산까지 붙이는 방식 | Apache-2.0 |
