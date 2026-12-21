# 설치 파일

프라이데이를 Windows 11 PC에 설치 파일 하나로 설치하는 방법과, 그 설치 파일을 만드는 방법입니다. 소스에서 직접 설치하는 방법은 [install.md](install.md)에 있습니다.

> 설치 파일은 GitHub의 Windows 서버에서 빌드하고, 조용히 설치해 백엔드와 웹 화면이 뜨는 것까지 자동으로 확인합니다(`.github/workflows/package.yml`). 실제 PC에서만 볼 수 있는 것은 맨 아래의 "확인하지 못한 것"에 있습니다.

## 1. 설치 파일로 설치하기

준비물은 Windows 11, NVIDIA 그래픽 드라이버, 대화 모델 파일(GGUF)입니다. Python, Node.js, PostgreSQL, llama-server, 호출어 모델, 내장 음성의 모델은 설치 파일에 들어 있어 따로 깔지 않습니다.

1. 저장소의 Releases에서 `FridaySetup-<판>.exe`를 받아 실행합니다. 코드 서명이 없어 Windows가 "PC 보호" 창을 띄우면 "추가 정보"를 누른 뒤 "실행"을 누릅니다.
2. 관리자 권한 없이 지금 사용자의 계정에 설치합니다. 기본 위치는 `%LOCALAPPDATA%\Programs\Friday`입니다.
3. 시작 메뉴의 FRIDAY(`Friday.exe`)를 실행합니다. 처음 실행하면 설정 파일(`.env`)과 내장 DB를 만들고 테이블을 올린 뒤 프라이데이를 띄웁니다.
4. 첫 설정 화면에서 모델 파일을 가져옵니다.

알아 둘 것:

- **데이터의 자리**: 설정(`.env`), 로그, DB, 가져온 모델은 `%LOCALAPPDATA%\Friday`에 놓입니다. 프로그램 폴더와 따로라서 새 판을 덮어 설치해도 남습니다. 다른 곳에 두려면 Windows의 환경변수 `FRIDAY_DATA_DIR`에 폴더를 적습니다.
- **내장 DB**: 설치 파일의 PostgreSQL을 프라이데이가 켜고 끕니다. 자료는 `var\pgdata`에 있고, 이 PC 안에서만(127.0.0.1) 접속을 받습니다. 포트는 처음 실행할 때 55432부터 비어 있는 것을 골라 `.env`의 `FRIDAY_DB_PORT`에 적습니다. 이미 쓰는 PostgreSQL을 쓰려면 `.env`의 `FRIDAY_DB_SERVER_ENABLED=false`로 두고 `FRIDAY_DB_*`를 그 서버에 맞춥니다.
- **음성**: 음성 인식은 장치가 `auto`일 때 CUDA 12용 cuBLAS와 cuDNN 9를 찾지 못하면 CPU로 돕니다. 음성 합성은 설치 파일에 함께 담은 내장 음성(Supertonic 3)으로 하며, CPU로 돌아 GPU 메모리를 쓰지 않습니다. 목소리는 `.env`의 `FRIDAY_TTS_BUILTIN_SPEAKER`(F1~F5는 여성, M1~M5는 남성, 기본 F1)로 바꿉니다. CosyVoice 2는 들어 있지 않으며, 쓰려면 [install.md](install.md)의 안내대로 따로 준비합니다(준비하면 내장 음성 대신 그것으로 말합니다). 내장 음성이 이 PC에서 소리를 만드는지는 설치 폴더에서 `friday-cli.exe engines.tts --check`로 확인합니다(스피커로 내지는 않습니다).
- **명령줄 도구**: 설치 폴더의 `friday-cli.exe`는 설치된 Python으로 프라이데이의 명령을 돌립니다. 예: `friday-cli.exe shared.backup.restore <백업 파일>`(백업으로 되살리기), `friday-cli.exe deploy prepare`(설정 파일과 내장 DB 준비, `Friday.exe`가 띄울 때마다 스스로 합니다). 소스 설치의 `uv run python -m ...`에 해당합니다.
- **제거**: Windows의 "설치된 앱"에서 FRIDAY를 제거합니다. 프라이데이가 떠 있으면 트레이의 "종료"로 먼저 끕니다. 제거는 프로그램 폴더를 비우고, 이 설치를 가리키는 로그온 작업(`FRIDAY`)을 지우며, 데이터 폴더를 지울지는 묻습니다(기본은 남김).
- **라이선스**: 함께 담은 구성 요소의 라이선스와 목록은 설치 폴더의 `licenses`에 있습니다. 내장 음성의 모델은 BigScience OpenRAIL-M 라이선스라 쓰임새의 제한이 있습니다(동의 없는 사칭 금지, 기계가 만든 소리임을 밝힐 것 등). 전문은 `licenses\Supertonic-3.txt`입니다.

## 2. 설치된 모양

```
<설치 폴더>\
  Friday.exe            창 없이 프라이데이를 띄우는 실행 파일
  friday-cli.exe        명령줄 도구
  version.txt           판 번호와 만든 커밋
  app\                  프라이데이의 코드(저장소 루트와 같은 모양), 웹 화면의 빌드
  runtime\python\       Python 3.12와 의존성
  runtime\node\         Node.js
  runtime\pgsql\        PostgreSQL(내장 DB)
  runtime\llama\        llama-server와 CUDA 런타임
  licenses\             라이선스

%LOCALAPPDATA%\Friday\
  .env                  설정과 비밀 값(처음 실행할 때 만듦)
  var\logs\             로그(launcher.log, postgres.log, 구성 요소별 로그)
  var\pgdata\           내장 DB의 자료
  var\storage\          모델, 학습 데이터, 백업
```

`Friday.exe`는 환경변수 셋을 정해 설치된 Python을 부릅니다. 코드는 이 값으로 설치된 상태인지 알아봅니다(`shared/config/paths.py`).

| 환경변수 | 뜻 | 없을 때(소스 설치) |
| --- | --- | --- |
| `FRIDAY_DATA_DIR` | `.env`와 `var`가 놓이는 폴더 | 저장소 루트 |
| `FRIDAY_RUNTIME_DIR` | 함께 담은 프로그램의 폴더(`runtime`) | 함께 담은 프로그램 없음(PATH와 `.env`의 위치를 씀) |
| `FRIDAY_LAUNCHER_PATH` | 로그온 작업이 부를 실행 파일 | `python -m scheduler`를 부름 |

`.env`에 프로그램의 위치(`FRIDAY_ENGINE_LLAMA_SERVER_PATH`, `FRIDAY_BACKUP_PG_DUMP_PATH`, `FRIDAY_WATCH_NODE_PATH` 등)를 적으면 함께 담은 것 대신 그것을 씁니다.

## 3. 설치 파일 만들기

GitHub Actions의 `package` 워크플로가 만듭니다. 설치와 관련된 파일을 고친 PR에서는 빌드와 설치 시험이 돌고, 설치 파일이 그 실행의 산출물(Artifacts)로 남습니다. 릴리스에 올리려면 Actions에서 `package`를 main으로 직접 실행하면서 `release`를 켭니다. 릴리스는 초안(draft)으로 올라가고, 공개는 GitHub의 Releases에서 직접 합니다.

Windows PC에서 직접 만들 때는 uv, Node.js 22, Git, Inno Setup 6.3 이상, Visual Studio(또는 Build Tools)의 C++ 구성 요소가 필요합니다.

```
uv sync
uv run python -m deploy.package
```

`dist\FridaySetup-<판>.exe`와 `.sha256` 파일이 생깁니다. 판 번호는 `pyproject.toml`의 것을 씁니다. 단계는 순서대로 다음과 같고, `--skip`과 `--only`로 고를 수 있습니다.

| 단계 | 하는 일 |
| --- | --- |
| `app` | Git이 추적하는 코드만 옮깁니다. 시험, 빌드 도구, `.env`는 담지 않고, `.env`류가 섞이면 멈춥니다. |
| `web` | 웹 화면을 빌드하고 운영에 쓰는 의존성만 설치해 옮깁니다. |
| `python` | uv로 Python 3.12를 받아 옮기고, `uv.lock`의 의존성을 해시를 확인하며 설치합니다. |
| `node` | 빌드에 쓴 Node.js의 실행 파일을 옮깁니다. |
| `postgres`, `llama` | 판과 SHA-256이 고정된 묶음(`deploy/package/components.py`)을 받아 필요한 파일만 풉니다. |
| `vcruntime` | Visual C++ 런타임을 PostgreSQL과 llama-server의 곁에 둡니다. |
| `launcher` | `deploy/windows/launcher/Launcher.cs`를 Windows의 .NET Framework 컴파일러로 빌드합니다. |
| `licenses`, `version` | 라이선스 글과 구성 요소의 목록, 판 번호와 커밋을 적습니다. |
| `compile` | Python 파일을 미리 번역해 둡니다. |
| `installer` | `deploy/windows/installer/friday.iss`를 Inno Setup으로 컴파일합니다. |

함께 담는 PostgreSQL이나 llama.cpp의 판을 올릴 때는 `components.py`의 주소와 SHA-256을 함께 바꿉니다. 받은 파일의 SHA-256이 다르면 빌드가 멈춥니다.

## 확인하지 못한 것

설치 시험은 장치가 없는 서버에서 돌아, 마이크, 스피커, 표시 창, 트레이, 음성 서버를 끄고 띄웁니다. 아래는 실제 PC에서 봐야 합니다.

- 설치 마법사의 화면(한국어 문구, 바로 가기, 끝난 뒤 실행)과 "PC 보호" 창을 지나 설치되는지
- `Friday.exe`로 띄웠을 때 콘솔 창 없이 표시 창과 트레이가 뜨는지, 트레이의 "종료"가 내장 DB까지 내리는지
- 함께 담은 llama-server가 NVIDIA GPU에서 모델을 올리는지
- 함께 담은 내장 음성(Supertonic 3)이 Windows에서 모델을 올려 스피커로 말하는지, 목소리(F1)가 들을 만한지, 문장 사이가 어색하게 벌어지거나 끊기지 않는지
- 첫 설정 화면의 자동 시작이 `Friday.exe`를 가리키는 로그온 작업을 등록하고, 제거할 때 지워지는지
- 사용자 이름에 한글이나 빈칸이 있는 계정에서의 설치와 실행
- 새 판을 덮어 설치한 뒤 데이터가 이어지는지, DB의 테이블이 올라가는지
- 제거할 때 데이터를 지울지 묻는 창
