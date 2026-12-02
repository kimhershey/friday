# 구조와 규칙

P0 뼈대 기준의 구조입니다. 기능을 더할 때 이 문서의 규칙을 따릅니다. 규칙의 대부분은 자동 검증이 확인합니다.

## 실행 단위와 연결

```
브라우저 ──▶ 웹 서버(Next.js BFF) ──IF-02──▶ 백엔드(FastAPI) ──▶ PostgreSQL
    │                                         ▲   │                  ▲
    └── IF-10(모델 파일 올리기만) ────────────┤   └─IF-06─▶ 추론 서버 │ IF-04(작업 테이블)
                              IF-03(양방향)   │                      │
                         호스트 에이전트 ─────┘      작업 실행기 ─────┘

작업 실행기 ── 띄우고 지켜봄 ──▶ 백엔드, 웹 서버, 호스트 에이전트, 추론 서버(자리마다 하나)
```

- 브라우저는 웹 서버에만 붙습니다. PostgreSQL, 파일 저장소에 직접 붙지 않습니다.
- 브라우저가 백엔드에 직접 닿는 길은 모델 파일 올리기(IF-10) 하나입니다. 웹 서버가 권한을 확인하고 받아 준, 한 번 쓰는 짧은 표가 있어야 하고, 백엔드는 웹 서버의 출처와 PUT만 엽니다.
- 가져오기처럼 오래 걸리는 일은 백엔드가 작업 테이블에 등록만 하고, 작업 실행기가 집어 가 처리합니다(IF-04).
- 추론 서버(llama.cpp 서버)는 작업 실행기의 GPU 관리자가 자리 테이블을 읽어 올리고 내립니다. 자리 배정을 저장하면 다음 살핌(기본 2초)에 맞춰지므로 "모델 바꾸기"라는 작업이 따로 없습니다. 실행 파일의 위치는 환경변수(`FRIDAY_ENGINE_LLAMA_SERVER_PATH`)로 받고, 어느 GPU를 쓸지는 코드가 정하지 않습니다.
- 모델 가져오기는 일곱 단계(받기, 확인, 라이선스 기록, 프로필 연결, 시험 적재, 측정, 등록)의 작업 하나입니다. 시험 적재 동안에는 GPU 관리자가 자리의 서버를 내려 GPU를 비워 주고, 끝나면 다시 올립니다. 한국어로 답하지 못하는 대화 모델은 등록되지 않습니다.
- 자리 배정이 GPU 메모리 예산 안에 드는지는 `shared/domain/gpu_budget.py`의 한 가지 셈으로 백엔드(저장 전)와 작업 실행기(올리기 전)가 함께 확인합니다.
- GPU 메모리는 작업 실행기만 잽니다. GPU 관리자의 감시기가 간격(`FRIDAY_GPU_MONITOR_SECONDS`, 기본 5초)마다 재서 settings 테이블의 한 줄(`gpu.memory_status`)에 잰 시각과 함께 적고, 백엔드는 그 줄을 읽어 시스템 판(`GET /system/overview`)과 PC 상태 조회 도구에 씁니다. 간격의 세 배(적어도 15초)보다 오래된 값은 작업 실행기가 멈춘 것으로 보고 모른다고 답합니다.
- 대화의 답을 다 보낸 뒤에 할 일(오래된 턴을 요약으로 접기, 기억할 사실 뽑기)은 백엔드가 답과 따로 돌립니다. 짧은 추론 호출이라 작업 테이블에 올리지 않고, 실패해도 대화는 이어집니다.
- 기억한 사실은 관련도 검색 없이 최근 것부터 실행 명세의 예산(`context.memory_summary`)까지 시스템 메시지에 붙입니다. 외부 자료를 읽은 턴에서 나온 기억은 확인 대기로 들어가, 사용자가 기억 창에서 확인하기 전에는 모델에 보내지 않습니다.
- 음성 상태는 한 줄기로 흐릅니다. 호스트 에이전트가 듣기 상태(대기, 듣는 중, 후속 대기, 음소거)와 소리 크기 측정값(초당 30번, 전체 크기와 16개 대역)을 IF-03으로 보내면, 백엔드의 음성 세션 서비스가 프라이데이의 일(생각, 말하기 등)과 합쳐 여덟 가지 상태를 정하고, 상태 전달 서비스가 화면 모드와 함께 사건 스트림 하나(`/voice-status/stream`)로 내보냅니다. 웹 서버가 그 스트림을 그대로 전하고(`/api/voice-status/stream`), 화면의 가운데 마크가 받아 그립니다.
- 소리 크기 측정값은 듣는 중의 마이크와 말하는 중의 스피커 것만 화면으로 갑니다. 그 밖의 상태에서 온 값은 백엔드가 버립니다. 받는 쪽이 느리면 지난 값은 버리고 가장 새 값만 보냅니다.
- 음성 턴은 이렇게 흐릅니다. 호스트 에이전트가 호출어 뒤의 말을 IF-03으로 넘기면(`voice.utterance.*`), 백엔드의 음성 턴 서비스가 음성 인식 서버(IF-07)로 글로 바꾸고 대화 서비스로 답을 만듭니다. 답은 문장이 나오는 대로 음성 합성 서버(IF-07)에서 소리로 바꿔 호스트 에이전트로 보내고(`speech.*`), 호스트 에이전트는 문장을 내기 시작할 때마다 알립니다. 백엔드는 그 알림으로 실제로 소리 낸 데까지만 기록합니다.
- 듣기 상태는 호스트 에이전트의 듣기 상태 기계(`agent/wake/listening_state.py`)가 정합니다. 장치도 연결도 모르는 계산이고, 마이크의 토막과 감지 결과를 받아 할 일(말 넘기기, 상태 알리기, 재생 멈추기)을 돌려줍니다. 호출어 전의 소리는 어디에도 남기지 않고 보내지도 않습니다. 마이크, 스피커, 호출어 감지, 말소리 감지는 약속(`agent/audio/ports.py`, `agent/wake/ports.py`)으로만 쓰고, 장치와 모델을 다루는 구현은 뒤에 더합니다.
- 끼어들기는 호스트 에이전트가 먼저 압니다. 프라이데이가 말하는 중에 호출어나 말소리가 들리면 재생을 멈추고 그 까닭을 알린 뒤 새 말을 넘깁니다. 화면의 정지 단추는 웹 서버를 거쳐 백엔드(`POST /voice-session/stop`)가 호스트 에이전트에 멈추라고 알립니다.
- 화면 모드(최소화·음성, 최대화)는 화면의 단추와 호스트 에이전트(트레이, 말) 양쪽에서 바꿀 수 있고, 어느 쪽에서 바뀌어도 같은 스트림으로 모든 화면에 알립니다. 표시 창을 다루는 호스트 에이전트(`display` 기능)가 붙기 전에는 최대화로 시작합니다.
- IF-02(웹 서버 → 백엔드)와 IF-03(호스트 에이전트 ↔ 백엔드)은 연결마다 다른 서비스 토큰을 씁니다.
- 로그인은 없습니다. 모든 포트는 127.0.0.1에만 열고, 웹 서버는 Host와 출처를 확인합니다. 호스트 에이전트가 화면을 띄울 때 쓰는 화면 토큰은 P2에서 더합니다.

## 의존 규칙

| 규칙 | 확인하는 곳 |
| --- | --- |
| 실행 프로그램(`backend`, `scheduler`, `agent`)은 서로를 import하지 않고 통신으로만 만납니다. | `tests/architecture` |
| `agent`는 DB를 쓰지 않습니다. | `tests/architecture` |
| `shared`, `harness`, `eval`은 실행 프로그램을 import하지 않습니다. `shared`는 `harness`를, `harness`는 `eval`을 import하지 않습니다. | `tests/architecture` |
| `harness`와 `eval`은 DB를 쓰지 않습니다. 도구, 실행 기록, 추론 엔진은 인터페이스로 넘겨받습니다. | `tests/architecture` |
| 백엔드의 router는 DB와 repository를 직접 쓰지 않습니다(router → service → repository/adapter). | `tests/architecture` |
| 파이썬 파일의 맨 위에 파일 헤더 주석(`@file`, `@description`, `@module`)을 둡니다. | `tests/architecture` |
| 웹의 `common`과 `i18n`은 `features`와 `app`을 import하지 않고, `features`는 `app`을 import하지 않습니다. | 웹 lint |
| 화면 문구를 컴포넌트에 직접 적지 않습니다. `src/i18n/locales`에 둡니다. | 웹 lint |
| `ko.ts`와 `en.ts`는 같은 키 구조를 가집니다. | 웹 type-check, 웹 test |
| `.env.example`은 설정 묶음과 같은 환경변수를 담고, 비밀 값을 담지 않습니다. | `shared/tests` |

## 디렉터리

```
backend/app/
  core/          앱 조립, 설정, 오류 응답, 서비스 토큰 확인
  routers/       HTTP와 WebSocket의 진입점
  services/      업무 로직
  repositories/  DB 접근
  adapters/      바깥 시스템과의 연결
  ports/         adapter가 따르는 약속
  schemas/       API 요청과 응답의 모양
  tools/         내장 도구(등록 항목과 실행). 게이트웨이가 등급 판정과 승인을 마친 뒤에 부름
scheduler/
  assembly.py    본체의 네 부분(감시, GPU 관리자, GPU 메모리 감시, 작업 큐)을 설정으로 조립하고 함께 돌림
  watch/         프로세스 감시(등록부, 재시작 정책, 감시기)
  gpu/           GPU 관리자(자리 배정에 맞춰 추론 서버를 올리고 내림, 시험 적재, GPU 메모리를 재서 백엔드에 알림)
  jobs/          작업 큐(집어 가기, 살아 있다는 알림, 취소, 멈춘 작업 되돌리기)
    model_import/  모델 가져오기 처리기(내려받기, GGUF 머리 읽기, 프로필 고르기, 대화 시험)
agent/
  link/          백엔드와의 연결
  audio/         마이크와 스피커의 약속, 음성 재생 대기열, 소리 크기 측정값 계산
  wake/          호출어와 말소리 감지의 약속, 말의 시작과 끝 정하기, 듣기 상태 기계
  voice/         음성 대화(장치, 듣기 상태, 백엔드 연결을 잇는 자리)
engines/
  runtime.py     엔진 하나를 올리고 요청을 한 번에 하나씩 넘기는 실행기
  health.py, errors.py  상태 확인 경로(`/health`), 오류 응답
  stt/           음성 인식 서버(약속, 서비스, 경로, 앱)
  tts/           음성 합성 서버(약속, 서비스, 경로, 앱)
harness/
  messages.py    표준 메시지(모델과 주고받는 말의 한 가지 모양)
  spec.py        자리별 실행 명세의 모양
  engines/       추론 엔진 인터페이스, llama.cpp와 OpenAI 호환 어댑터, 프로필 읽기, 입력 변환
  prompts/       지시문 조각(pieces/<이름>.<버전>.md)과 읽기
  context/       컨텍스트 조립, 상황 정보 블록, 토큰 어림
  parsing/       문장 분할, 한국어 점검, 추론 내용 분리, 도구 호출 수집
  loop/          턴 실행기, 실행 모드, 한계, 도구 제공자 인터페이스, 실행 기록
profiles/
  models/        모델 프로필(모델마다 파일 하나)
  specs/         자리별 실행 명세(<자리>.toml, 모델용은 <자리>.<프로필>.toml)
eval/
  sets/          평가 세트(한국어 대화, 음성 대답)
  *.py           평가 실행기, 채점 규칙, 변경 판정, 모의 도구 제공자
shared/
  config/        설정 묶음
  logging/       로그와 비밀 값 가리기
  db/            테이블 묶음, 마이그레이션, 공용 저장소(설정, 모델, 작업)
  domain/        공용 낱말(운영 모드, 자리, 모델 상태, 작업 단계, 음성 상태, 화면 모드), GPU 예산 셈, 잰 GPU 메모리를 알리는 모양
  protocol/      메시지 봉투, 처리기 등록부, 서비스 토큰, IF-03의 메시지(연결, 듣기 상태, 측정값, 화면 모드, 말 넘기기, 음성 재생),
                 IF-07의 경로와 모양(음성 인식, 음성 합성)
  ports/, storage/  파일 저장소의 약속과 로컬 구현
web/src/
  app/           페이지 진입(주 화면 `/`, 상태 표시 화면 `/overlay`), 라우팅, API route
  features/<domain>/{components,hooks,lib,services,types}
                 hud(주 화면의 틀, 시스템 판, 메뉴), chat(대화 판), models(모델 창), memory(기억 창),
                 voice-status(가운데 마크, 검은 막, 상태 이름표, 상태 표시 화면)
  common/        여러 feature가 함께 쓰는 코드
    components/  판, 떠 있는 창의 틀
    server/      웹 서버 전용: 백엔드 호출(서비스 토큰), API 경로의 공통 처리, 요청 출처 확인
    services/    브라우저가 웹 서버(BFF)를 부르는 공통 코드
    hooks/, lib/, styles/, types/
  i18n/          표시 언어와 문구
```

## 기능을 더하는 자리

이후 단계와 2단계(웹캠 화면 제어)에서 기존 코드를 고치지 않고 덧붙일 수 있게, 다음을 등록 방식으로 만들었습니다.

| 더할 것 | 방법 |
| --- | --- |
| 설정 | `shared/config/settings.py`에 설정 묶음을 더하고 `.env.example`에 같은 묶음을 더합니다. |
| 테이블 | `shared/db/bundles.py`에 테이블 묶음을 등록합니다. 묶음마다 마이그레이션이 따로 갑니다. |
| 연결의 메시지 종류 | 연결의 `router`에 종류, 내용 모델, 처리기를 등록합니다(`shared/protocol/router.py`). |
| 긴 작업 | `shared/domain/jobs.py`에 작업의 종류를 더하고, `scheduler/jobs/`에 그 종류의 처리기를 만들어 `scheduler/assembly.py`에서 등록합니다. 백엔드는 `JobsRepository.create`로 등록만 합니다. |
| 자리 | `shared/domain/models.py`의 자리 정의에 한 줄을 더합니다. 예산 셈과 자리판이 그 정의를 따릅니다. |
| 지켜볼 프로세스 | `scheduler/watch/units.py`의 등록부에 실행 방법, 띄우는 조건, 운영 모드별 동작을 더합니다. |
| 모델 | `profiles/models/<이름>.toml` 하나를 더합니다. `match`에 이름의 조각을 적어 두면 가져올 때 자동으로 연결됩니다. 코드를 고치지 않습니다(EX-06). |
| 추론 엔진 | `harness/engines/`에 `ChatEngine` 인터페이스를 따르는 어댑터를 더합니다. |
| 도구 | `backend/app/tools/`에 `Tool`(`base.py`)을 따르는 도구를 만들고 `builtin.py`의 목록 끝에 더합니다. 기본 등급, 인자에 따른 등급 올림, 사람이 읽는 요약을 도구가 정하고, 검증, 승인, 시간 제한, 기록은 게이트웨이가 맡습니다. 게이트웨이를 거치지 않고 실행하는 길은 만들지 않습니다. |
| 지시문 | `harness/prompts/pieces/`에 새 버전 파일을 더하고, 실행 명세에서 버전을 바꿉니다. |
| 소리 장치, 호출어와 말소리 감지 | `agent/audio/ports.py`, `agent/wake/ports.py`의 약속을 따르는 구현을 더합니다. 듣기 상태와 재생 대기열은 그대로 씁니다. |
| 음성 인식, 음성 합성 | 모델을 돌리는 엔진은 `engines/stt/ports.py`, `engines/tts/ports.py`의 약속을 따르는 구현으로 더합니다. 서버를 거치지 않으려면 백엔드의 `ports/speech_engines.py`를 따르는 어댑터를 더합니다. |
| 평가 항목 | `eval/sets/<세트>.toml`에 항목을 더하고 세트의 version을 올립니다. |
| 화면 문구 | `web/src/i18n/locales/ko.ts`와 `en.ts`에 같은 키로 더합니다. |
| 화면 기능 | `web/src/features/<domain>/`을 만들고, 진입점만 `web/src/app/`에 둡니다. |
| 기능 창 | 창의 내용을 `web/src/features/<domain>/components/`에 만들고, `web/src/features/hud/types/windows.ts`의 `AVAILABLE_WINDOWS`에 이름을 더한 뒤 `HudWindows`에서 떠 있는 창의 틀에 넣습니다. |
| 화면이 부르는 API | `web/src/app/api/`의 경로를 `withLocalApi`로 감싸고, 백엔드 호출은 feature의 `services/*Server.ts`에서 `common/server/backendClient`로 합니다. 브라우저는 백엔드를 직접 부르지 않습니다(모델 파일 올리기만 한 번 쓰는 표로 직접 올립니다). |

## 저장하는 곳

- PostgreSQL에는 메타데이터만 둡니다.
- 모델, 표본, 내보낸 파일, 음성 파일, 백업은 파일 저장소(Data Storage)에 두고, DB에는 `종류/이름` 모양의 키만 남깁니다. 로컬 절대 경로를 식별자로 쓰지 않습니다.
- 로그는 실행 단위마다 `var/logs/<이름>.log`에 남깁니다. 토큰과 비밀번호는 로그에서 가립니다.
