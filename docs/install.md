# 설치와 복구

새 PC에 프라이데이를 설치하고, 설치한 뒤에 점검하고, 백업으로 되살리는 방법입니다. 목표 운영체제는 Windows 11입니다.

설치 파일(`FridaySetup-<판>.exe`) 하나로 설치하는 방법은 [packaging.md](packaging.md)에 있습니다. 이 문서는 저장소를 받아 소스에서 설치하는 방법입니다.

> 설치 단계의 로직은 Linux에서 빈 폴더와 빈 DB로 처음부터 돌려 확인했습니다. Windows에서만 쓰는 부분(`install.ps1`, 로그온 작업, 전원 설정)은 아직 실제 PC에서 확인하지 못했습니다. 맨 아래의 "확인하지 못한 것"을 함께 보세요.

## 1. 준비물

설치 스크립트는 아래 프로그램을 **대신 깔지 않고**, 있는지만 확인합니다. 먼저 깔아 둡니다.

| 프로그램 | 쓰는 곳 | 메모 |
| --- | --- | --- |
| Windows 11 | 운영체제 | |
| NVIDIA 그래픽 드라이버 | 모델 추론 | `nvidia-smi`가 PATH에 있어야 GPU 메모리를 잽니다. 없으면 `.env`의 `FRIDAY_ENGINE_NVIDIA_SMI_PATH`에 위치를 적습니다. |
| Git | 저장소 받기 | |
| [uv](https://docs.astral.sh/uv/) | Python과 의존성 | Python 3.12 이상은 uv가 맞춰 줍니다. |
| Node.js 22 이상 | 웹 서버 | |
| PostgreSQL 16 이상 | 메타데이터 저장 | 설치할 때 정한 관리자(`postgres`) 계정의 암호가 필요합니다. `pg_dump`, `pg_restore`가 PATH에 있어야 백업이 됩니다(PostgreSQL의 `bin` 폴더). 두 프로그램은 서버와 같은 판(주 번호)이어야 하고, 다르면 백업과 복원을 하지 않고 알려 줍니다. PATH에 넣지 않으려면 `.env`의 `FRIDAY_BACKUP_PG_DUMP_PATH`, `FRIDAY_BACKUP_PG_RESTORE_PATH`에 위치를 적습니다. |
| Chrome | 웹 검색, 사이트 열기 | 선택. 없으면 그 기능만 쓰지 못합니다. |
| llama.cpp의 `llama-server` | 대화 모델 추론 | 선택이지만 없으면 대화할 수 없습니다. GPU용으로 빌드된 것을 받습니다. |

winget으로 깔 때의 예시입니다. 꾸러미 이름은 실제 PC에서 확인하지 못했습니다. 다르면 `winget search <이름>`으로 찾으세요.

```
winget install Git.Git
winget install astral-sh.uv
winget install OpenJS.NodeJS.LTS
winget install PostgreSQL.PostgreSQL.16
winget install Google.Chrome
```

## 2. 설치

저장소를 받고, 저장소 폴더에서 설치 스크립트를 돌립니다.

```
git clone https://github.com/kimhershey/friday.git
cd friday
powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1
```

스크립트는 Python 의존성을 맞춘 뒤(`uv sync`), 아래 단계를 순서대로 봅니다. 이미 되어 있는 단계는 건드리지 않으므로, 중간에 멈췄거나 무엇을 고친 뒤에는 그대로 다시 돌리면 됩니다.

| 이름 | 구분 | 하는 일 |
| --- | --- | --- |
| `tools` | 필수 | Python, Node.js, npm, `pg_dump`, `pg_restore`가 있는지 확인합니다. 없으면 알려 주고 멈춥니다. |
| `env` | 필수 | `.env`가 없으면 `.env.example`에서 만들고, 비어 있는 DB 암호와 서비스 토큰 세 개를 만들어 넣습니다. 이미 있는 값은 바꾸지 않습니다. |
| `web` | 필수 | 웹 화면의 의존성을 설치하고(`npm ci`) 빌드합니다. 소스가 빌드보다 새것일 때만 다시 합니다. |
| `database` | 필수 | `.env`의 계정으로 접속해 보고, 안 되면 PostgreSQL 관리자 계정으로 계정과 데이터베이스를 만듭니다. 그 뒤 테이블을 최신으로 올립니다. |
| `storage` | 필수 | 모델, 학습 데이터, 백업이 놓이는 폴더(`FRIDAY_STORAGE_ROOT`)를 만듭니다. |
| `chrome` | 선택 | Chrome이 있는지 확인합니다. |
| `engine` | 선택 | `.env`에 `llama-server`의 위치가 적혀 있는지 확인합니다. |
| `speech-models` | 선택 | 호출어를 가리는 모델(`FRIDAY_AGENT_WAKE_MODEL`, 기본 `small`, 500MB쯤)과 음성 인식 모델(`FRIDAY_STT_MODEL`, 기본 `large-v3-turbo`, 1.6GB쯤)을 미리 내려받아 `var/wake-model`과 `var/stt-model`에 둡니다. 인터넷이 필요하고 몇 분 걸립니다. 받지 못했거나 건너뛰면 프라이데이가 처음 뜰 때 받습니다. |
| `voice-model` | 선택 | 프라이데이가 말하는 내장 음성(Supertonic 3)의 모델(130MB쯤)을 내려받아 `var/tts-model/supertonic-3`에 둡니다. 인터넷이 필요합니다. 받지 못했거나 건너뛰면 Windows의 한국어 음성으로 대신 말합니다. CosyVoice를 설정했으면 받지 않습니다. |
| `autostart` | 선택 | 로그온하면 프라이데이를 시작하는 작업(`FRIDAY`)을 작업 스케줄러에 등록합니다. |
| `power` | 선택 | 전원 설정의 "절전 모드 해제 타이머 허용"을 "사용"으로 바꿉니다. |

필수 단계가 풀리지 않으면 그 뒤의 단계는 하지 않습니다. 선택 단계는 풀리지 않아도 설치가 끝납니다.

`database` 단계에서 계정을 만들어야 하면 **PostgreSQL 관리자 계정의 암호를 묻습니다.** 암호는 설치하는 동안만 쓰고 어디에도 저장하지 않습니다. 묻지 않게 하려면 환경변수 `FRIDAY_INSTALL_PG_ADMIN_PASSWORD`에 넣어 실행합니다. 관리자 계정의 이름이 `postgres`가 아니면 `FRIDAY_INSTALL_PG_ADMIN_USER`에 적습니다.

`database` 단계가 풀리지 않을 때는 다음을 봅니다.

- **"PostgreSQL에 닿지 못했습니다"**: 서비스가 떠 있는지(`Get-Service postgresql*`), `.env`의 `FRIDAY_DB_HOST`와 `FRIDAY_DB_PORT`가 맞는지 봅니다.
- **"관리자 계정으로 접속하지 못했습니다"**: PostgreSQL을 설치할 때 정한 관리자 계정(`postgres`)의 암호를 넣었는지 봅니다. `.env`의 `FRIDAY_DB_PASSWORD`가 아닙니다.
- **"계정이 이미 있는데 .env의 암호와 다릅니다"**: `.env`의 `FRIDAY_DB_PASSWORD`를 그 계정의 암호로 고치거나, `-ResetDbPassword`를 붙여 다시 실행합니다.
- 한국어 Windows에 설치한 PostgreSQL은 오류 메시지가 한국어(`lc_messages`가 `Korean_Korea.949`)라, 접속을 거절할 때 까닭을 알리지 못하고 연결만 끊습니다. 설치는 이것을 "거절당함"으로 보고 위의 순서(계정과 데이터베이스를 만든 뒤 암호를 견줌)로 풉니다. 다만 까닭을 가리지 못하므로, 암호가 맞는데도 "암호와 다릅니다"가 나오면 `pg_hba.conf`가 이 PC(`127.0.0.1`, `::1`)의 암호 접속(`scram-sha-256`)을 받는지 봅니다.

옵션은 다음과 같습니다.

| 옵션 | 뜻 |
| --- | --- |
| `-List` | 단계의 목록만 봅니다. |
| `-Check` | 아무것도 바꾸지 않고, 되어 있는지만 봅니다(설치 뒤 점검). |
| `-Skip autostart,power` | 적은 단계를 건너뜁니다. 여럿이면 쉼표로 잇습니다. |
| `-ResetDbPassword` | DB 계정이 이미 있는데 암호가 `.env`와 다르면, 계정의 암호를 `.env`의 값으로 바꿉니다. |

PowerShell 없이 같은 일을 하려면(Linux에서 개발할 때 등) 다음과 같이 합니다.

```
uv sync
uv run python -m deploy install
uv run python -m deploy check
```

## 3. 설치한 뒤에 손으로 할 것

1. `.env`를 열어 `FRIDAY_ENGINE_LLAMA_SERVER_PATH`에 `llama-server`의 위치를 적습니다.
2. GPU 메모리의 예산은 고치지 않아도 됩니다. 작업 실행기가 뜰 때 nvidia-smi로 재어 `FRIDAY_GPU_TOTAL_MEMORY_MB`를 GPU의 크기로, `FRIDAY_GPU_BUDGET_NORMAL_MB`를 그때 비어 있는 메모리에서 `FRIDAY_GPU_AUTO_HEADROOM_MB`(1024)를 뺀 값으로 `.env`에 고쳐 적습니다. 손으로 정한 값을 쓰려면 `FRIDAY_GPU_AUTO_BUDGET=false`로 둡니다. 모델은 이 예산에 드는 것만 자리에 넣을 수 있습니다.
3. 다른 사람의 PC에 설치해 주는 경우, 대화를 학습 데이터로 모으지 않게 하려면 `FRIDAY_FEEDBACK_COLLECTION_DEFAULT=false`로 둡니다.
4. 프라이데이를 시작합니다.

   ```
   uv run python -m scheduler
   ```

   작업 실행기가 뜨면서 DB의 테이블을 최신으로 올리고, 백엔드, 웹 서버, 호스트 에이전트를 띄워 지켜봅니다. Windows에서는 호스트 에이전트가 프라이데이의 창을 직접 띄웁니다. 창은 WebView2 런타임으로 그리는데, Windows 11에는 들어 있습니다. 최대화 모드에서는 주 모니터에 프라이데이 화면이 뜨고, 최소화·음성 모드에서는 부른 동안에만 막과 마크가 다른 창 위에 뜹니다(주 모니터가 아닌 모니터에는 막만). 게임처럼 화면을 독점하는 프로그램이 앞에 있으면 막과 마크를 띄우지 않고(`FRIDAY_AGENT_DISPLAY_OVER_FULLSCREEN`), 막과 마크는 화면 캡처와 녹화에 찍히지 않습니다(`FRIDAY_AGENT_DISPLAY_CAPTURE_EXCLUDED`). 프라이데이가 띄운 창만 화면을 쓰도록 화면 토큰을 확인하므로, 일반 브라우저로는 화면이 열리지 않습니다("프라이데이가 띄운 화면에서만 열 수 있습니다"). 창이 뜨지 않으면 로그 폴더(`FRIDAY_LOG_DIR`)의 `display.log`를 보고, 급하면 `.env`에 `FRIDAY_AGENT_DISPLAY_ENABLED=false`와 `FRIDAY_WATCH_SCREEN_TOKENS_ENABLED=false`를 두고 브라우저에서 `http://127.0.0.1:3000`(`.env`의 `FRIDAY_WEB_PORT`)을 엽니다. 끝낼 때는 트레이의 "종료"를 고르거나 Ctrl+C를 누릅니다.

   처음 열면 주 화면 대신 첫 설정 화면이 뜹니다. "마이크와 스피커"에서는 마이크로 소리가 들어오는지 보고, 쓸 마이크와 스피커를 고르고, "시험 소리 듣기"로 스피커를 확인하고, "프라이데이"라고 세 번 불러 호출어를 알아듣는지 봅니다(고른 장치는 저장되어 다음에 켤 때도 그대로 씁니다. 장치의 목록은 호스트 에이전트가 뜰 때 읽으므로, 뒤에 꽂은 장치가 보이지 않으면 프라이데이를 다시 띄웁니다). "모델 가져오기"에서는 이 PC의 점검(Windows 11, GPU 메모리, 디스크의 남은 공간, Chrome)과 모델의 상태를 보이고, "모델 가져오기"로 모델 창을 열어 대화 모델을 가져와 자리에 넣을 수 있습니다. "자동 시작"에서는 PC를 켤 때 함께 시작할지와 깨우기 타이머를 켜고 끄고, Windows 자동 로그인이 켜져 있는지 보고, 프라이데이가 시작할 때의 모드(최소화·음성 모드 또는 최대화 모드)를 고릅니다(아래 4절과 5절). 여기서 고른 마이크와 스피커, 자동 시작, 시작할 때의 모드는 뒤에 설정 창의 음성, 운영 모드, 화면 탭에서도 바꿀 수 있습니다. "마지막 확인"에서 "시작"을 누르면 첫 설정을 마치고, 다음부터는 주 화면이 바로 뜹니다. 점검에 맞지 않는 것이 있어도 마칠 수 있습니다.
5. 메뉴의 모델 창에서 모델 파일(GGUF)을 가져오고 자리에 넣습니다.
6. 마이크와 스피커는 Windows의 기본 장치를 씁니다. 다른 장치를 쓰려면 `.env`의 `FRIDAY_AGENT_AUDIO_INPUT_DEVICE`, `FRIDAY_AGENT_AUDIO_OUTPUT_DEVICE`에 장치 이름(일부만 적어도 됩니다)을 적습니다. Windows의 설정에서 데스크톱 앱의 마이크 접근이 켜져 있어야 합니다.
7. 호출어 "프라이데이"를 가리는 작은 음성 인식 모델(`FRIDAY_AGENT_WAKE_MODEL`, 기본 `small`, 500MB쯤)은 설치의 `speech-models` 단계가 `var/wake-model`에 받아 둡니다. 그 단계를 건너뛰었거나 받지 못했으면 호스트 에이전트가 처음 뜰 때 한 번 내려받고, 이때만 인터넷이 필요합니다. 내려받아 읽는 동안에는 불러도 알아듣지 못하며, 첫 설정 화면의 호출어를 불러 보는 칸과 설정 창의 음성 탭에 준비하는 중이라고 보입니다. 내려받지 못하면 로그에 "호출어를 들을 수 없습니다"가 남고 같은 자리에 읽지 못했다고 보이며, PC 제어와 화면의 글 대화는 그대로 됩니다. 불러도 잘 알아듣지 못하면 첫 설정 화면의 그 칸이나 설정 창의 음성 탭에서 말소리 문턱과 호출어 일치를 바꿉니다.
8. 말을 글로 바꾸는 음성 인식 서버는 작업 실행기가 함께 띄웁니다. 모델(`FRIDAY_STT_MODEL`, 기본 `large-v3-turbo`, 1.6GB쯤)은 설치의 `speech-models` 단계가 `var/stt-model`에 받아 둡니다. 받아 두지 않았으면 서버가 처음 뜰 때 한 번 내려받으며, 이때만 인터넷이 필요합니다. 내려받는 동안에는 말을 알아듣지 못하고, 내려받지 못하면 간격을 늘려 가며 다시 시도합니다. GPU에서 돌리려면 NVIDIA 드라이버와 함께 CUDA 12용 cuBLAS와 cuDNN 9 라이브러리를 Windows가 찾을 수 있는 곳(PATH)에 두어야 합니다(faster-whisper의 설치 안내를 따릅니다). GPU가 없거나, 장치가 `auto`인데 이 라이브러리들을 찾지 못하면 CPU로 돌고 느려집니다(찾지 못한 파일은 `var/logs/stt.log`에 적힙니다). GPU로 띄우는 동안에는 음성 인식의 몫으로 GPU 메모리 예산에서 3GB를 떼어 둡니다(`FRIDAY_GPU_STT_RESERVED_MB`). CPU로 돌리려면 `FRIDAY_STT_DEVICE=cpu`로 둡니다.
9. 프라이데이는 내장 음성(Supertonic 3)으로 말합니다. 모델은 설치의 `voice-model` 단계가 `var/tts-model/supertonic-3`에 받아 두고, 작업 실행기가 띄우는 음성 합성 서버가 CPU로 돌립니다(GPU 메모리를 쓰지 않습니다). 목소리는 `FRIDAY_TTS_BUILTIN_SPEAKER`로 고릅니다. F1~F5는 여성, M1~M5는 남성 목소리이고 기본은 F1(차분하고 흔들림 없는 여성 목소리)입니다. 말하는 빠르기는 `FRIDAY_TTS_SPEED`, 쓰는 CPU 스레드의 수는 `FRIDAY_TTS_BUILTIN_CPU_THREADS`입니다. 모델을 받지 못했으면 Windows에서는 Windows의 한국어 음성(Microsoft Heami)으로 대신 말하고, 그것도 없으면 음성 합성 서버를 띄우지 않아 답이 화면의 대화 판에 글로만 나옵니다. 그동안 말로 물으면 말 대신 짧은 안내음이 나고, 주 화면의 알림 판에 음성으로 들려주지 못했다는 카드가 뜹니다. 안내음을 끄려면 `FRIDAY_AGENT_AUDIO_FAILURE_TONE_VOLUME=0`으로 둡니다. 내장 음성의 모델은 BigScience OpenRAIL-M 라이선스라 쓰임새의 제한이 있습니다(`deploy/package/licenses/Supertonic-3.txt`). 엔진이 소리를 만드는지는 `uv run python -m engines.tts --check`로 확인합니다(서버를 띄우지 않고 문장 하나를 만들어 봅니다). 목소리를 따라 하는 CosyVoice 2로 말하게 하려면 아래의 "음성 합성 준비(CosyVoice 2, 선택)"를 따릅니다.
10. 스피커로 들을 때는 프라이데이가 말하는 중에 "프라이데이"라고 불러 끼어듭니다. 헤드셋을 쓰면 `FRIDAY_AGENT_VOICE_BARGE_IN_ON_SPEECH=true`로 두어 아무 말로나 끼어들 수 있습니다. 스피커로 낸 프라이데이의 소리는 마이크에서 지웁니다(반향 제거, `FRIDAY_AGENT_AUDIO_ECHO_CANCELLATION`). 스피커로 들으면서도 말소리로 끼어들고 싶으면, 프라이데이가 제 목소리에 스스로 끊기지 않는지 먼저 확인한 뒤에 위의 값을 true로 둡니다.

### 음성 합성 준비(CosyVoice 2, 선택)

내장 음성 대신 CosyVoice 2로 말하게 하는 방법입니다. 준비하지 않아도 프라이데이는 내장 음성으로 말합니다. CosyVoice 2는 자기 Python 환경(3.10)에서만 돌아, 프라이데이와 따로 깝니다. 이 부분은 실제 PC에서 아직 확인하지 못했습니다.

1. CosyVoice를 받아 그 안내대로 Python 3.10 환경을 만들고 필요한 꾸러미를 깝니다.

   ```
   git clone --recursive https://github.com/FunAudioLLM/CosyVoice.git
   ```

2. 모델 `FunAudioLLM/CosyVoice2-0.5B`를 프라이데이 저장소의 `var/tts-model/CosyVoice2-0.5B`에 받습니다(다른 곳에 두었으면 `FRIDAY_TTS_MODEL_DIR`에 적습니다). CosyVoice의 안내에 있는 `snapshot_download`를 쓰면 됩니다.
3. `.env`에 CosyVoice 환경의 Python 실행 파일과 받아 둔 저장소의 폴더를 적습니다.

   ```
   FRIDAY_TTS_COSYVOICE_PYTHON=C:/tools/cosyvoice-env/python.exe
   FRIDAY_TTS_COSYVOICE_REPO_DIR=C:/tools/CosyVoice
   ```

4. 프라이데이의 목소리가 될 기준 음성을 만듭니다. CosyVoice 2는 5~10초의 녹음과 그 글을 받아 그 목소리로 말합니다. 기준 음성은 다른 오픈소스 음성 합성인 MeloTTS(MIT 라이선스)의 한국어 목소리로 만듭니다. MeloTTS를 그 안내대로 깐 뒤(Windows에서는 Docker를 권한다고 적혀 있습니다), MeloTTS를 깐 Python으로 프라이데이 저장소에서 다음을 돌립니다.

   ```
   <MeloTTS의 python> engines/tts/make_reference_voice.py
   ```

   `var/storage/speech/reference`에 `voice.wav`와 `voice.txt`가 생깁니다. 읽힐 문장은 `--text`로, 빠르기는 `--speed`로 바꿉니다. `.env`의 `FRIDAY_STORAGE_ROOT`를 바꿨으면 `--storage-root`에 같은 값을 적습니다. 두 파일은 Git에 올라가지 않습니다. 목소리를 바꾸려면 같은 이름의 두 파일을 다른 녹음과 그 글로 바꿔 넣고 프라이데이를 다시 시작합니다.
5. 프라이데이를 다시 시작하면 작업 실행기가 음성 합성 서버를 CosyVoice 2로 띄웁니다. 띄우는 동안에는 음성 합성의 몫으로 GPU 메모리 예산에서 3GB를 더 떼어 둡니다(`FRIDAY_GPU_TTS_RESERVED_MB`). 3GB는 재지 않은 어림이므로, 시스템 판의 GPU 메모리를 보고 고칩니다.

## 4. PC가 켜지면 자동으로 시작

`autostart` 단계가 등록하는 작업은 다음과 같습니다.

- 이름은 `FRIDAY`, 설치를 돌린 Windows 계정이 로그온하면 시작합니다.
- 저장소 폴더에서 `.venv\Scripts\python.exe -m scheduler`를 띄웁니다. 그 계정의 화면에서 보통 권한으로 돌고, 시간 제한이 없으며, 이미 돌고 있으면 또 띄우지 않습니다.
- 콘솔 창이 하나 보입니다. 이 창을 닫으면 프라이데이가 끝납니다.

저장소 폴더를 옮겼으면 설치 스크립트를 다시 돌려 작업을 새 위치로 바꿉니다. 지우려면 작업 스케줄러에서 `FRIDAY`를 지우거나 `schtasks /Delete /TN FRIDAY`를 실행합니다.

첫 설정 화면의 "자동 시작" 단계에서도 이 작업을 켜고 끌 수 있습니다. 켜면 호스트 에이전트가 설치 스크립트와 같은 작업을 등록하고, 끄면 작업 `FRIDAY`를 지웁니다. 작업이 있어도 다른 폴더의 프라이데이를 띄우게 되어 있으면 꺼진 것으로 보이고, 다시 켜면 이 폴더로 바뀝니다. 같은 단계에서 고른 "시작할 때의 모드"는 프라이데이가 뜰 때마다 입힙니다(고르지 않았으면 최소화·음성 모드).

PC를 켰을 때 로그온까지 저절로 되게 하려면 **Windows의 자동 로그인**을 따로 켜야 합니다(`netplwiz` 또는 Sysinternals의 Autologon). 자동 로그인을 켜면 PC를 켜는 누구나 그 계정으로 들어가게 되므로, 프라이데이는 이 설정을 대신 바꾸지 않습니다. 첫 설정 화면은 자동 로그인이 켜져 있는지만 읽어서 보입니다.

## 5. 전원

- `power` 단계는 지금 쓰는 전원 관리 옵션에서 "절전 모드 해제 타이머 허용"을 "사용"으로 바꿉니다. 이 값이 "사용"이 아니면 잠든 PC를 예약 시각에 깨우지 못합니다. 전원 관리 옵션을 다른 것으로 바꾸면 다시 확인합니다(`-Check`). 첫 설정 화면의 "자동 시작" 단계에서도 이 값을 켜고 끌 수 있습니다(끄면 "사용 안 함").
- PC를 깨워서 하는 예약이 남아 있으면, 프라이데이는 "꺼 줘"라는 말에 완전히 끄는 대신 최대 절전으로 들어갑니다. 최대 절전이 꺼져 있으면 관리자 권한으로 `powercfg /hibernate on`을 실행해 켭니다.
- 완전히 꺼진 PC를 정해 둔 시각에 켜는 일은 Windows가 할 수 없습니다. 필요하면 메인보드(BIOS/UEFI)의 예약 전원 켜기(RTC Alarm, Resume by Alarm 등)를 직접 설정합니다.
- 정전 뒤에 전기가 돌아오면 PC가 저절로 켜지게 하는 일(PW-09)도 메인보드의 몫입니다. BIOS/UEFI에서 전원이 돌아왔을 때의 동작(제조사에 따라 Restore on AC Power Loss, AC Back, After Power Loss, AC Power Recovery 등)을 "Power On"(또는 "Always On")으로 바꿉니다. 그 뒤는 4절대로입니다: Windows 자동 로그인이 켜져 있으면 로그온까지 저절로 되고, 로그온 작업이 프라이데이를 다시 띄웁니다. 자동 로그인을 켜지 않았으면 PC는 켜지지만 프라이데이는 누군가 로그온한 뒤에 시작합니다. 프라이데이가 꺼져 있던 동안 지나간 예약은 다시 뜬 뒤에 놓쳤다고 알립니다.

## 6. 설치 뒤 점검

```
powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -Check
```

아무것도 바꾸지 않고 단계마다 되어 있는지만 봅니다. 필수 단계가 모두 되어 있으면 끝난 부호가 0입니다. 새 판을 받은 뒤나 무언가 이상할 때 먼저 돌려 봅니다.

## 7. 백업과 복원

백업은 프라이데이가 스스로 합니다. 기본은 매일 03:00이고, 설정 창의 백업 탭에서 주기를 바꾸거나 바로 백업할 수 있습니다. PC가 꺼져 있어 놓친 백업은 켜진 뒤에 합니다.

- 백업 파일은 `FRIDAY_STORAGE_ROOT` 아래의 `backups` 폴더에 `friday-backup-<날짜>-<시각>_E0900.zip`으로 놓이고(시각은 `FRIDAY_TIMEZONE`의 시각, 뒤의 `E0900`은 UTC보다 9시간 앞선다는 뜻), 새것부터 7개(`FRIDAY_BACKUP_KEEP`)만 남습니다. 다른 디스크에도 두려면 이 폴더를 따로 복사해 둡니다.
- 들어 있는 것: DB 전체(설정, 기억, 예약, 대화와 활동 기록, 학습 표본의 목록)와 학습 표본, 내보낸 묶음, 실행 기록 파일.
- **들어 있지 않은 것**: 모델 파일, `.env`(DB 암호, 서비스 토큰, 프로그램의 위치), MCP 서버에 넘기는 비밀 값.

### 같은 PC에서 되살리기

프라이데이를 멈춘 뒤 저장소 폴더에서 실행합니다.

```
uv run python -m shared.backup.restore <백업 파일> --replace
```

- 체크섬을 먼저 확인하고, 파일이 깨졌으면 DB에 손대지 않습니다.
- 되살리다 실패하면 DB는 되살리기 전 그대로 남습니다.
- 지금 DB에 자료가 있으면 `--replace` 없이는 멈춥니다. `--replace`를 주면 덮어쓰기 전에 지금 DB를 `backups\before-restore-<시각>.dump`로 떠 둡니다.
- 끝나면 프라이데이를 다시 시작합니다.

### 새 PC로 옮기기

1. 새 PC에 1~2절대로 설치합니다.
2. 옛 PC의 백업 파일(zip)을 새 PC로 복사합니다.
3. 프라이데이를 시작하기 전에 되살립니다. 새로 설치한 DB는 비어 있으므로 `--replace`가 필요 없습니다.

   ```
   uv run python -m shared.backup.restore <백업 파일>
   ```

4. 명령이 알려 주는 모델을 모델 창에서 다시 가져옵니다. 모델 파일은 백업에 없습니다.
5. 3절의 `.env` 값(`llama-server`의 위치, GPU 메모리)과 MCP 서버의 비밀 값을 새 PC에 맞게 다시 넣습니다.
6. 프라이데이를 시작합니다. 예약과 기억이 그대로 있는지 예약 창과 기억 창에서 확인합니다.

## 8. 새 판으로 올리기

```
git pull
powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1
```

프라이데이를 멈추고 돌립니다. 의존성, 웹 빌드, 테이블 가운데 바뀐 것만 다시 맞춥니다. 그 뒤 다시 시작합니다.

## 확인하지 못한 것

아래는 실제 Windows PC에서 아직 돌려 보지 못했습니다. 1단계 끝에 한꺼번에 확인합니다.

- `install.ps1`이 Windows PowerShell 5.1과 PowerShell 7에서 도는지, 한글이 깨지지 않는지
- 위에 적은 winget 꾸러미 이름
- `npm.cmd`를 찾아 부르는지
- 로그온 작업을 보통 권한으로 등록할 수 있는지(안 되면 관리자 권한의 PowerShell이 필요합니다), 로그온하면 실제로 뜨는지, 3분 안에 준비되는지
- 콘솔 창 없이 띄우는 방법(지금은 창이 하나 보입니다)
- `powercfg`로 깨우기 타이머를 바꿀 때 관리자 권한이 필요한지, 한국어 Windows의 출력에서 값을 제대로 읽는지
- 전원 케이블을 뽑았다 꽂았을 때(메인보드를 "Power On"으로 둔 뒤) PC가 켜지고 프라이데이가 다시 시작하는지(PW-09)
- 첫 설정 화면에서 로그온 작업을 등록하고 지우는 일과 깨우기 타이머를 켜고 끄는 일(호스트 에이전트가 보통 권한으로 `schtasks`, `powercfg`를 부릅니다), 레지스트리에서 자동 로그인을 읽는 일, 고른 모드로 실제로 시작하는지
- Windows에서 `pg_dump`, `pg_restore`로 백업하고 되살리기
- 내장 음성(Supertonic 3): Linux에서 실제 모델로 음성 합성 서버를 띄워 한국어 문장을 소리로 만들고 음성 인식으로 되받아 적어 확인했습니다. Windows에서 모델을 올려 스피커로 말하는지, 목소리가 들을 만한지, 숫자와 영어 낱말을 어떻게 읽는지는 보지 못했습니다.
- 음성 합성: CosyVoice 2를 Windows에 까는 일, 실제 모델로 한국어 문장을 소리로 만드는지와 걸리는 시간, MeloTTS로 만든 기준 음성의 목소리가 들을 만한지, GPU 메모리를 실제로 얼마나 쓰는지
- 설치의 `speech-models` 단계가 실제로 두 모델을 받아 두는지(이곳에서는 내려받는 곳이 막혀 있어 받는 데까지는 돌려 보지 못했습니다), 그렇게 받아 둔 것을 호스트 에이전트와 음성 인식 서버가 다시 받지 않고 쓰는지
- 음성 인식 서버가 실제 모델을 내려받아 올리는지, GPU에서 도는지(cuBLAS와 cuDNN을 찾는지), 한국어를 받아 적는 정확도와 걸리는 시간, GPU 메모리를 실제로 얼마나 쓰는지(예산에서 떼어 둔 3GB는 재지 않은 어림입니다)
- 실제 마이크와 스피커로 듣고 말하기, 호출어 "프라이데이"를 알아듣는 정도와 걸리는 시간, 장치를 뽑았다 꽂았을 때, 열려 있는 마이크가 PC의 자동 절전을 막는지
