# FRIDAY

이 PC 한 대에서 돌아가는 오픈소스 기반 음성 AI 비서 "프라이데이"입니다. 한국어로 대화하고, 말로 부르면 듣고 답하며, 필요한 일을 PC에서 대신 수행하는 것을 목표로 합니다.

## 지금 상태

1단계 개발의 **P0 뼈대**와 **P1 텍스트 대화, 모델 관리**의 대부분이 들어 있습니다. 음성, 도구 같은 기능은 아직 없습니다.

| 단계 | 내용 | 상태 |
| --- | --- | --- |
| P0 | 저장소 구조, 설정, DB, 프로세스 골격, 프로세스 감시, 자동 검증 | 이 저장소에 있음 |
| P1 | 텍스트 대화, 모델 관리 | 진행 중 (대화 요약이 남음) |
| P2 | 음성 대화, 상태 표시와 오버레이 | 예정 |
| P3 | 도구, 권한, MCP, 주 화면의 판과 기능 창 | 예정 |
| P4 | 알람, 예약, 전원 | 예정 |
| P5 | 화면 이해와 조작 | 예정 |
| P6 | 피드백과 학습 데이터 | 예정 |
| P7 | 설치, 복원, 첫 설정 | 예정 |

P0에서 실제로 동작하는 것은 다음과 같습니다.

- 작업 실행기가 백엔드, 웹 서버, 호스트 에이전트를 순서대로 띄우고, 멈추면 다시 띄웁니다. 반복해서 실패하면 알립니다.
- 호스트 에이전트가 백엔드에 양방향 연결을 맺고, 끊기면 다시 잇습니다.
- 웹 화면의 시스템 판이 웹 서버, 백엔드, 데이터베이스, 호스트 에이전트의 상태를 보여 줍니다.
- 모든 포트는 이 PC 안(127.0.0.1)에서만 열립니다. 실행 단위 사이의 호출에는 서비스 토큰이 붙습니다.

P1에서 실제로 동작하는 것은 다음과 같습니다.

- 메뉴의 모델 창에서 이 PC의 모델 파일(GGUF 등)을 올려 가져옵니다. 작업 실행기가 일곱 단계로 검증하고, 지나간 모델만 자리에 넣을 수 있습니다.
- 자리마다 쓸 모델을 고르면 GPU 메모리 예산 안에 드는지 바로 셈해 보여 주고, 예산을 넘는 조합은 저장하지 않습니다.
- 주 대화 자리의 모델을 바꾸면 작업 실행기가 추론 서버(llama.cpp 서버)를 그 모델로 다시 띄웁니다.
- 주 화면의 대화 판에서 글로 묻고, 답을 생성되는 대로 봅니다. 답하는 중에 정지할 수 있고, 대화는 저장되어 다시 열어도 이어집니다.

추론 서버를 쓰려면 `.env`의 `FRIDAY_ENGINE_LLAMA_SERVER_PATH`에 llama-server 실행 파일의 위치를 적습니다.

## 구조

| 디렉터리 | 맡은 일 | 실행 단위 |
| --- | --- | --- |
| `web/` | 화면과 웹 API(Next.js BFF). 브라우저는 여기에만 붙습니다. | 웹 서버 |
| `backend/` | 대화, 추론, 데이터 처리의 API(FastAPI). router → service → repository/adapter | 백엔드 |
| `scheduler/` | 프로세스 감시, 작업 큐(모델 가져오기), GPU 관리(추론 서버 올리고 내리기). 이후 단계에서 알람과 전원이 더해집니다. | 작업 실행기 |
| `agent/` | 이 PC의 소리, 화면, 입력을 다루는 쪽. 지금은 백엔드와의 연결만 있습니다. | 호스트 에이전트 |
| `harness/` | 모델을 둘러싼 턴 실행, 컨텍스트 조립, 출력 해석, 추론 엔진 어댑터. 백엔드와 작업자가 함께 씁니다. | 라이브러리 |
| `profiles/` | 모델 프로필과 자리별 실행 명세(설정 파일) | |
| `eval/` | 평가 세트와 평가 실행기. 모델이나 실행 명세를 바꾸기 전에 점수를 비교합니다. | 도구 |
| `shared/` | 설정, 로그, DB, 통신 규약, 파일 저장소. 파이썬 실행 단위가 함께 씁니다. | 라이브러리 |
| `tests/` | 구조 규칙 검사와 실행 단위 사이의 통합 테스트 | |
| `docs/` | 구조 설명과 사용한 오픈소스의 라이선스 목록 | |

자세한 규칙과 기능을 더하는 방법은 [docs/structure.md](docs/structure.md)에 있습니다.

## 준비물

- Python 3.12 이상과 [uv](https://docs.astral.sh/uv/)
- Node.js 22 이상
- PostgreSQL 16 이상(이 PC 안에서 실행)

목표 운영체제는 Windows 11입니다. 개발과 자동 검증은 Linux에서도 됩니다.

## 처음 설정

1. 의존성을 설치합니다.

   ```
   uv sync
   cd web
   npm ci
   cd ..
   ```

2. `.env.example`을 `.env`로 복사하고 값을 채웁니다. `.env`는 Git에 올리지 않습니다.

   - `FRIDAY_DB_PASSWORD`: PostgreSQL 계정의 비밀번호
   - `FRIDAY_IF02_WEB_BACKEND_TOKEN`, `FRIDAY_IF03_AGENT_BACKEND_TOKEN`: 서로 다른 서비스 토큰. 아래 명령을 두 번 돌려 나온 값을 하나씩 넣습니다.

   ```
   uv run python -m shared.protocol.service_token
   ```

3. PostgreSQL에 `.env`에 적은 계정과 데이터베이스를 만든 뒤 테이블을 만듭니다.

   ```
   uv run python -m shared.db.migrate upgrade
   ```

## 실행

웹을 한 번 빌드한 뒤 작업 실행기를 띄우면, 작업 실행기가 나머지를 띄우고 지켜봅니다.

```
cd web
npm run build
cd ..
uv run python -m scheduler
```

브라우저에서 `.env`의 웹 주소(기본값은 `http://127.0.0.1:3000`)를 열면 시스템 판이 보입니다. 끝낼 때는 작업 실행기에 Ctrl+C를 누릅니다.

실행 단위를 하나씩 띄울 수도 있습니다.

```
uv run python -m backend.app
uv run python -m agent
cd web
npm run dev
```

## 검증

한 번에 모두 돌립니다.

```
uv run python scripts/verify.py
```

하나씩 돌릴 때는 다음과 같습니다.

| 대상 | 명령 |
| --- | --- |
| 파이썬 형식 | `uv run ruff format --check .` |
| 파이썬 lint | `uv run ruff check .` |
| 파이썬 type-check | `uv run mypy` |
| 파이썬 test | `uv run pytest` |
| 웹 lint | `npm run lint` (`web/` 안에서) |
| 웹 type-check | `npm run type-check` |
| 웹 test | `npm test` |
| 웹 build | `npm run build` |

DB가 필요한 테스트는 `FRIDAY_TEST_DATABASE_URL`이 있을 때만 돕니다. 값이 없으면 건너뜁니다. 이 테스트는 그 데이터베이스의 `public` 스키마를 지우고 다시 만들므로, 반드시 테스트 전용 데이터베이스를 지정합니다.

## 라이선스

GPL-3.0입니다. 사용한 오픈소스의 목록은 [docs/third-party-licenses.md](docs/third-party-licenses.md)에 있습니다.
