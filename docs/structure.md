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
- 작업 창(UI-04)은 그 작업 테이블을 읽습니다. 백엔드의 작업 서비스(`backend/app/services/job_service.py`, `/jobs`)가 끝나지 않은 작업을 앞에 놓아 내주고, 한 건의 진행 기록(단계가 시작된 때, 처리기가 남긴 알림, 끝난 때)을 내주고, 취소를 받습니다. 작업에 넘긴 값, 결과, 실패의 속 설명은 화면으로 내보내지 않습니다. 주인이 있는 작업(가져오기는 모델, 묶음 만들기는 묶음, 평가는 평가 기록)의 취소는 주인 서비스의 `cancel_job`에 맡겨, 모델 창이나 학습 데이터 창에서 취소한 것과 같게 주인의 기록도 닫습니다. 웹은 `features/jobs`가 창이 열려 있는 동안 3초마다 다시 묻습니다. 대화 모델은 `show_window` 도구로 이 창을 말로 엽니다.
- 끝난 작업은 말로 알립니다(AG-06, VR-12). 백엔드의 `job_report_service.py`가 끝났지만 아직 살피지 않은 작업(`jobs.reported_at`이 빈 것)을 읽어 살핀 시각을 적고, 정해 둔 글(`job_phrases.py`)을 알림 서비스(`schedule_notice_service.py`)에 넘깁니다. 사용자가 시킨 작업(모델 가져오기, 학습 데이터 묶음, 모델 평가, 직접 시킨 백업)은 잘 끝났을 때와 실패했을 때 모두 알리고, 스스로 도는 백업은 실패했을 때만, 자동 점수와 취소한 작업은 알리지 않습니다. 알림 서비스는 명령 예약의 결과, 끝난 작업, 놓친 예약의 보고를 듣거나 답하는 중이 아닐 때 하나씩 말합니다. 10분 동안 틈이 없었거나(조용한 시간, 호스트 에이전트가 떨어져 있음, 긴 대화) 말하다 사용자의 말에 끊긴 보고는 `unheard_report_service.py`가 settings 테이블의 `voice.unheard_reports`에 적어 두고(10건, 3일까지), 음성 턴이 사용자의 말을 알아들으면(`VoiceTurnService`의 `on_heard`) 그 대답이 끝난 뒤에 하나로 묶어 다시 알립니다. 다시 알리는 말은 조용한 시간에도 합니다. 정지 단추나 "그만"으로 멈춘 보고는 들은 것으로 봅니다.
- 추론 서버(llama.cpp 서버)는 작업 실행기의 GPU 관리자가 자리 테이블을 읽어 올리고 내립니다. 자리 배정을 저장하면 다음 살핌(기본 2초)에 맞춰지므로 "모델 바꾸기"라는 작업이 따로 없습니다. 실행 파일의 위치는 환경변수(`FRIDAY_ENGINE_LLAMA_SERVER_PATH`)로 받고, 어느 GPU를 쓸지는 코드가 정하지 않습니다.
- 모델 가져오기는 일곱 단계(받기, 확인, 라이선스 기록, 프로필 연결, 시험 적재, 측정, 등록)의 작업 하나입니다. 시험 적재 동안에는 GPU 관리자가 자리의 서버를 내려 GPU를 비워 주고, 끝나면 다시 올립니다. 한국어로 답하지 못하는 대화 모델은 등록되지 않습니다.
- 자리 배정이 GPU 메모리 예산 안에 드는지는 `shared/domain/gpu_budget.py`의 한 가지 셈으로 백엔드(저장 전)와 작업 실행기(올리기 전)가 함께 확인합니다. 자리의 모델이 쓸 수 있는 예산은 운영 모드의 예산에서 음성 서버의 몫을 뺀 값입니다. 몫은 작업 실행기가 GPU로 띄우는 서버의 것만 셉니다(`speech_gpu_reserve_mb`, `FRIDAY_GPU_STT_RESERVED_MB`, `FRIDAY_GPU_TTS_RESERVED_MB`).
- 음성 인식 서버(`python -m engines.stt`)와 음성 합성 서버(`python -m engines.tts`)는 작업 실행기의 음성 서버 관리자(`scheduler/gpu/speech_servers.py`)가 띄우고 지켜봅니다. 모델은 자리 테이블이 아니라 그 서버의 설정(`FRIDAY_STT_*`, `FRIDAY_TTS_*`)에서 정하고, 관리자는 운영 모드만 봅니다. 음성 합성 서버는 CosyVoice의 위치가 설정돼 있을 때만 띄웁니다. 기본과 양보 모드에서는 띄워 두고, GPU로 도는 서버는 최소 모드에서 내립니다(`FRIDAY_STT_DEVICE=cpu`이면 최소 모드에서도 둡니다). 서버가 준비됐는지는 `/health`로 보고, 처음에 모델을 내려받는 동안은 `FRIDAY_SPEECH_SERVERS_LOAD_TIMEOUT_SECONDS`까지 기다립니다. 모델을 올리지 못한 서버는 스스로 끝나고(`engines/serve.py`), 관리자가 추론 서버와 같은 정책으로 간격을 늘려 가며 다시 띄웁니다. 모델 창의 `stt`, `tts` 자리는 아직 이 서버들과 이어져 있지 않습니다.
- 구성 요소가 정해 둔 시간(`FRIDAY_WATCH_FAILURE_WINDOW_SECONDS`) 안에 `FRIDAY_WATCH_MAX_FAILURES`번 멈추면 작업 실행기는 그 시간만큼 쉬었다가 다시 띄우고, 그때 사용자에게 알립니다(PW-07, `scheduler/watch/trouble.py`). 백엔드나 호스트 에이전트가 멈춘 때에는 화면과 음성으로 알릴 길이 없으므로 작업 실행기가 Windows의 알림 창(메시지 상자, `scheduler/watch/windows_dialog.py`)을 직접 띄웁니다. 감시기가 지켜보는 백엔드, 웹 서버, 호스트 에이전트와 GPU 관리자의 추론 서버, 음성 서버 관리자의 음성 서버가 모두 같은 알림을 씁니다. 창은 한 번에 하나만 띄우고, 같은 구성 요소는 `FRIDAY_WATCH_FAILURE_DIALOG_REPEAT_SECONDS`가 지나야 다시 띄웁니다. 알리는 글은 `shared/domain/component_trouble.py`에 표시 언어마다 있습니다. Windows가 아니거나 `FRIDAY_WATCH_FAILURE_DIALOG_ENABLED=false`면 로그에만 남깁니다.
- 작업 실행기가 띄운 프로세스(백엔드, 웹 서버, 호스트 에이전트, 추론 서버, 음성 서버)는 Windows 작업 개체로 작업 실행기에 묶어 둡니다(`scheduler/watch/process_tether.py`). 콘솔 창을 닫거나 강제로 끝내 작업 실행기가 정리할 틈 없이 끝나도 운영체제가 함께 끝내므로, 웹 서버가 3000번 포트를 쥔 채 남아 다음에 켠 웹 서버가 "포트 사용 중"으로 뜨지 못하는 일이 없습니다. 그 프로세스가 다시 띄운 프로그램(호스트 에이전트가 열어 준 메모장, 프라이데이 브라우저, 상태 표시 창)은 묶지 않습니다.
- 음성 합성은 CosyVoice 2입니다. CosyVoice는 자기 Python 환경(3.10)과 묶여 있어 프라이데이의 환경에 함께 깔 수 없으므로, 음성 합성 서버의 엔진(`engines/tts/cosyvoice_engine.py`)이 그쪽 Python으로 작업자 프로세스(`engines/tts/cosyvoice_worker.py`)를 띄우고 표준 입출력으로 문장과 소리를 주고받습니다(한 줄짜리 JSON과 그 뒤의 PCM 바이트). 작업자 파일은 프라이데이의 다른 코드를 가져오지 않고 3.10의 문법만 씁니다. 작업자가 죽거나 정해 둔 시간 안에 답하지 않으면 끝내고 다음 문장에서 다시 띄웁니다. 목소리는 기준 음성(짧은 녹음과 그 글)을 올릴 때 한 번 등록해 정하며, 기준 음성은 Data Storage의 `speech/reference/voice.wav`, `voice.txt`에 두고 Git에 올리지 않습니다. `engines/tts/make_reference_voice.py`는 다른 오픈소스 음성 합성(MeloTTS, MIT)의 한국어 목소리로 그 두 파일을 만드는 명령이고, MeloTTS를 깐 Python으로 돌립니다.
- GPU를 많이 쓰는 프로그램에 양보하기(NF-03): 양보할 프로그램(실행 파일의 이름)과 양보하는 방식은 설정 창의 운영 모드 탭에서 받아 백엔드(`yield_settings_service.py`, `/settings/yield`)가 settings 테이블의 `gpu.yield_policy`에 적습니다. 운영 모드(`gpu.operating_mode`)를 고치는 곳은 작업 실행기의 감시기(`scheduler/gpu/yield_watch.py`) 하나입니다. 간격(`FRIDAY_GPU_YIELD_WATCH_SECONDS`, 기본 3초)마다 켜져 있는 프로그램(`program_probe.py`, 프라이데이가 띄운 프로세스는 뺌)을 목록과 견주어, 하나라도 켜져 있으면 바로 양보 모드(방식이 "작은 모델로 바꿈")나 최소 모드("주 대화 모델을 내림")로 바꾸고, 모두 끝나면 `FRIDAY_GPU_YIELD_RETURN_SECONDS`(기본 20초)를 기다렸다가 일반 모드로 돌아옵니다. 바꾸자마자 추론 서버 관리자와 음성 서버 관리자를 한 번 맞추게 해 모델을 바로 내립니다. 이름을 다듬고 견주는 규칙은 백엔드와 작업 실행기가 `shared/domain/yield_policy.py`를 함께 씁니다. 백엔드는 자리의 실행 구성을 내줄 때마다 운영 모드를 읽어 그 모드의 자리에 넣은 모델로 답하고(`slot_runtime_service.py`), 양보하느라 모델이 없으면 까닭을 따로 알립니다(`gpu_yielded`). 양보 모드의 자리는 모델 창의 자리 배정 탭에서 운영 모드를 골라 넣습니다. 간격을 0으로 두면 살피지 않고 운영 모드도 건드리지 않습니다.
- GPU 메모리는 작업 실행기만 잽니다. GPU 관리자의 감시기가 간격(`FRIDAY_GPU_MONITOR_SECONDS`, 기본 5초)마다 재서 settings 테이블의 한 줄(`gpu.memory_status`)에 잰 시각과 함께 적고, 백엔드는 그 줄을 읽어 시스템 판(`GET /system/overview`)과 PC 상태 조회 도구에 씁니다. 간격의 세 배(적어도 15초)보다 오래된 값은 작업 실행기가 멈춘 것으로 보고 모른다고 답합니다.
- 설정 창에서 바꾸는 값은 settings 테이블에 두고 묶음마다 서비스를 따로 둡니다. 화면 설정(`ui_settings_service.py`, `/settings/ui`: 테마, 표시 언어, 움직임 줄이기)은 바뀌면 상태 스트림으로 열려 있는 모든 화면에 알립니다. 권한 설정(`permission_settings_service.py`, `/settings/permissions`: 승인의 대답을 기다리는 시간, 열어도 되는 내부 주소)은 백엔드가 뜰 때와 바뀔 때 승인 서비스와 웹 주소 문지기에 입힙니다. 저장된 값이 없으면 환경변수의 값을 쓰고, 환경변수로 허용한 내부 주소는 화면에서 빼지 못합니다. 승인을 묻는 방식, 대답이 없을 때의 처리, 4등급 금지 목록은 바꾸는 API를 두지 않습니다. 음성 탭의 마이크와 스피커(`audio_device_service.py`, `/audio/devices`), 운영 모드 탭의 자동 시작과 화면 탭의 시작할 때의 모드(`startup_service.py`, `/startup`)는 첫 설정 화면과 같은 API를 쓰고, Windows의 설정은 호스트 에이전트가 바꿉니다.
- 알람과 예약(SC-01~07)은 `schedules` 테이블에만 둡니다. 때를 읽고 다음 시각을 세는 규칙은 `shared/domain/schedules.py`(반복, 다음 시각)와 `shared/domain/schedule_phrases.py`("내일 7시", "10분 뒤" 같은 말을 모델 없이 읽기)에 있습니다. 백엔드의 `schedule_service.py`(`/schedules`)가 만들고 고칠 때마다 다음에 돌아오는 시각(`next_run_at`)을 함께 적고, 화면(예약 창)과 음성(예약 도구 `schedule_tools.py`)이 같은 서비스를 씁니다. 저장소(`shared/db/repositories/schedules_repository.py`)는 백엔드와 작업 실행기가 함께 쓰며, 작업 실행기의 예약 시계(`scheduler/timing/clock.py`)가 시각이 된 예약마다 수행 기록(`schedule_runs`)을 한 줄 넣고 다음 시각을 적으며, 울리는 쪽과 수행하는 쪽은 그 기록을 읽어 일합니다. PC가 꺼져 있어 놓친 예약(`FRIDAY_SCHEDULES_GRACE_SECONDS`보다 늦은 것)은 예약마다 정한 대로 건너뛰거나 바로 수행합니다. 한 번짜리 예약은 돌아온 뒤 지우고 기록만 남깁니다. 알람(SC-02)은 작업 실행기의 `scheduler/timing/ringer.py`가 수행 기록의 상태를 넘기며 울려야 하는 알람의 전체 목록을 IF-08(`scheduler/link/agent_server.py`, 규약 `shared/protocol/alarm_link.py`)로 호스트 에이전트에 알리고, 호스트 에이전트(`agent/link/scheduler_link.py`, `agent/audio/alarm_player.py`)는 목록이 비어 있지 않은 동안 알람음을 점점 크게 냅니다. "일어났어"나 "5분만 더" 같은 대답은 백엔드의 음성 턴이 듣고 `alarm_service.py`가 수행 기록을 고치며, 작업 실행기가 고쳐진 기록을 보고 그치거나 다시 울립니다. 백엔드와 추론 엔진이 내려가 있어도 알람은 울립니다. 알림(SC-03)도 같은 상태를 거치지만 소리를 되풀이하지 않으므로 호스트 에이전트에는 알리지 않습니다. 백엔드의 `schedule_notice_service.py`가 간격마다 수행 기록을 읽어, 울리는 알람과 알림의 목록을 상태 스트림(`alarms` 사건)으로 화면에 알리고, 새로 울리기 시작한 알림을 정해 둔 틀(`schedule_notice_phrases.py`)로 한 번 말한 뒤 잠깐(`FRIDAY_ALARM_REMINDER_ANSWER_SECONDS`) 호출어 없이 대답("꺼 줘", "5분 뒤에 다시")을 듣습니다. PC가 꺼져 있거나 잠들어 있어 제때 하지 못한 예약은 다음에 켜져 호스트 에이전트가 붙었을 때 한 번 말하고 `reported_at`을 적습니다(SC-06). 명령 예약(SC-04)은 백엔드의 `schedule_command_service.py`가 기다리는 수행 기록을 하나씩 집어 `unattended_turn_service.py`(하네스의 무인 예약 모드)로 수행하고, 결과를 수행 기록의 `result_summary`에 적은 뒤 말해도 되는 틈에 읽어 줍니다. 사람이 없어 승인을 받을 수 없으므로 도구 게이트웨이는 예약에 허락해 둔 등급(`unattended_grade`, 0~2)까지만 묻지 않고 수행하고(`tool_grading.py`의 `is_offered_unattended`, `refusal_reason`), MCP 서버의 도구는 쓰지 않으며, 외부 내용을 읽은 뒤에는 조회만 합니다. 모델이 준비되지 않았으면 `FRIDAY_SCHEDULES_COMMAND_WAIT_SECONDS`까지 기다렸다 수행하고, 수행하던 중에 백엔드가 내려가면 다시 수행하지 않고 실패로 남깁니다. "30분 뒤에 꺼 줘"(PW-01)는 전원 도구(`power_tools.py`)가 `when`에 적힌 때를 읽어 전원 예약(종류 `power`, 시킬 일의 자리에 전원 동작의 부호)으로 맞추고, 그 시각에는 같은 서비스가 다시 묻지 않고 호스트 에이전트에 시킵니다. 승인은 맞출 때 받고, 그 전에는 예약 지우기로 취소합니다. 시각은 `FRIDAY_TIMEZONE`의 시간대로 다룹니다.
- MCP 서버(EX-03)는 이 PC에서 띄운 프로세스만 씁니다(표준 입출력). 서버는 화면의 도구 창에서만 더하고(`/mcp/servers`), 모델이 부르는 도구에는 그 기능이 없습니다. 백엔드의 연결 서비스(`mcp_connection_service.py`)가 서버마다 연결을 맡는 작업을 하나 두고 요청을 차례로 넘기며, 서버는 처음 쓸 때 띄우고 끊기면 다음 요청 때 새로 띄웁니다. 서버 등록부 서비스(`mcp_server_service.py`)는 사용자가 검토해 쓰기로 하고 등급을 정한 도구만 `서버이름.도구이름`으로 도구 등록부에 올리고, 그때 본 정의 전체(설명, 입력 형식, 출력 형식, 주석)의 해시를 고정합니다. 부를 때마다 서버가 지금 알려 주는 정의와 대조해, 다르면 부르지 않고 다시 검토할 때까지 막습니다. 그 밖의 처리(형식 검증, 등급, 승인, 기록)는 내장 도구와 같은 게이트웨이를 지납니다. 공식 SDK는 `adapters/mcp_sdk_connector.py`에서만 씁니다. 화면은 도구 창의 MCP 서버 탭(`web/src/features/mcp/`)이고, 브라우저는 웹 서버의 `/api/mcp/servers` 경로만 부릅니다. 서버를 더할 때는 실행할 명령을 한 번 더 보여 준 뒤에 띄우고, 검토 화면에서는 정의가 바뀐 도구와 아직 검토하지 않은 도구를 앞에 놓습니다.
- 그림 파일과 PDF 읽기(VI-03): 대화 모델의 도구 `read_document`(`backend/app/tools/document_tools.py`)가 백엔드의 문서 서비스(`document_service.py`)를 부르고, 서비스는 호스트 에이전트에 파일의 한 쪽씩을 꺼내게 합니다(명령 `document.render`, 규약 `shared/protocol/host_document.py`). 호스트 에이전트(`agent/control/document_renderer.py`)는 PDF를 PDFium(pypdfium2)으로, 그림 파일을 Pillow로 읽어 그 쪽의 글 층과 PNG 그림을 돌려줍니다. PDF의 한 쪽에 글이 `FRIDAY_DOCUMENT_TEXT_LAYER_MIN_CHARACTERS`자 이상 들어 있으면 그 글을 그대로 쓰고, 모자라면(스캔한 쪽, 사진) 그림을 주 대화 자리의 모델에 보여 적힌 글을 옮겨 적게 합니다(`harness/loop/document_reader.py`, 지시문 조각 `document_reading`). 한 번에 `FRIDAY_DOCUMENT_PAGES_PER_CALL`쪽, `FRIDAY_DOCUMENT_MAX_CHARACTERS`자까지 읽고 이어서 읽을 쪽을 알려 줍니다. 쪽의 그림은 Data Storage에 두지 않고, 읽은 글은 밖에서 온 내용으로 다루며 학습 데이터로 모으지 않습니다. PDF와 그림 파일(PNG, JPG, BMP, GIF, WEBP, TIFF)만 읽습니다.
- 저장한 절차(AG-07): 자주 쓰는 여러 단계 작업을 이름과 단계의 글로 저장합니다(테이블 `procedures`, `backend/app/services/procedure_service.py`, 이름을 견주는 규칙은 `shared/domain/procedures.py`). 대화 모델의 도구(`backend/app/tools/procedure_tools.py`)가 저장(`save_procedure`), 보기(`get_procedures`), 실행(`run_procedure`), 지우기(`delete_procedure`)를 합니다. 실행은 따로 돌리는 것이 아니라 저장된 단계를 대화 모델에 돌려주는 것이고, 모델이 그 단계를 평소의 도구로 차례대로 수행하므로 단계마다 권한 등급과 승인이 그대로 적용됩니다. 모델이 이름을 알아듣도록 `run_procedure`의 설명에 지금 저장된 이름을 실어 보냅니다. 작업 창의 "저장된 절차" 탭(`web/src/features/procedures`, `/procedures`)은 목록과 단계를 보이고 지우며, 실행 단추는 대화 판에 그 절차를 실행하라는 말을 대신 적어 보냅니다(`features/chat/hooks/useChatRequest.ts`). 절차는 DB에 있으므로 백업에 함께 들어갑니다.
- 프로그램 실행 뒤의 창: `open_program`은 실행한 뒤 그 프로그램의 창이 뜨기를(최대 5초) 기다려 맨 앞으로 가져오고, 결과에 그 창의 제목을 적습니다(`agent/control/app_manager.py`의 `launch`). 기다리지 않으면 "메모장을 열어 테스트라고 써"의 글이 아직 앞에 있는 다른 창에 적힙니다. Windows 11의 메모장처럼 이미 떠 있던 창에 탭으로 열리는 프로그램은 그 창이 앞으로 바뀌는 것을 봅니다.
- 응답과 도구 실행을 나누기: 작은 모델(Gemma 4 E2B)은 생각에서는 도구를 쓰기로 해 놓고, 생각이 끝난 뒤 첫머리에 글을 쓰기 시작하면 "메모장을 열겠습니다"처럼 말만 하고 턴을 끝내곤 합니다(글을 먼저 쓴 뒤 도구까지 부르는 일은 드뭅니다). 그래서 턴 실행기는 모델이 도구를 부르지 않고 말로만 답했을 때 그 답(1. 응답)은 그대로 두고, 도구 실행 단계(2. 도구 실행)를 따로 부릅니다(`TurnRunner._tool_step`). 이 단계는 같은 입력에 생각에 이름이 나온 도구와 '할 일 없음'(`NO_ACTION_TOOL`)만 주고, 엔진에 글 없이 도구 호출만 내게 합니다(`ChatRequest.require_tool`, llama.cpp의 `tool_choice="required"`). 생각이 없으면 답이 일을 했다(하겠다)고 말할 때(`harness/parsing/action_claim.py`의 `claims_action`) 모든 도구를 줍니다. 받은 도구 호출은 먼저 낸 답에 이어 붙여 실행하고, 결과를 받은 모델이 한 일을 말합니다. 이번 턴에 이미 쓴 도구는 주지 않으므로, 결과를 전하는 말에서 같은 일을 두 번 하지 않으면서도 "찾아본 뒤 실행하기"의 다음 단계는 이어 갑니다. 생각에 도구 이름이 없어도, 도구를 이미 쓴 턴에서 답이 다음 일을 하겠다고 말하면("검색 버튼을 누르겠습니다", `promises_action`) 쓰지 않은 도구를 모두 줍니다. 끝난 일을 알리는 말("검색했습니다")은 셈하지 않습니다. 모델이 여는 토큰 없이 도구 호출을 글로 쓰는 경우가 있어, 답의 문장에 프로필의 특수 토큰(`neutralize`)이 들어 있으면 그 문장은 보이거나 읽히지 않게 뺍니다. '할 일 없음'을 골랐거나 줄 도구가 없으면 답만 남깁니다. 대화가 길어지면 템플릿이 지난 답의 생각을 지워 넣어 모델이 그 모양을 따라 생각을 건너뛰므로, 프로필의 `reasoning.prefill`(Gemma 4는 `<|channel>thought`)을 답의 첫머리에 미리 채워 늘 생각하게 합니다(`openai_compatible.py`의 `_should_prefill`). 도구 호출만 받는 요청은 엔진의 문법과 부딪혀 채우지 않습니다. 실행 명세의 `tools.separate_step`으로 끄고, 도구를 글 규약으로 넘기는 프로필에서는 쓰지 않습니다. 실행 기록에는 `tool_steps`와 모델 호출의 `tool_step`이 남습니다.
- 대화의 답을 다 보낸 뒤에 할 일(오래된 턴을 요약으로 접기, 기억할 사실 뽑기)은 백엔드가 답과 따로 돌립니다. 짧은 추론 호출이라 작업 테이블에 올리지 않고, 실패해도 대화는 이어집니다.
- 기억한 사실은 관련도 검색 없이 최근 것부터 실행 명세의 예산(`context.memory_summary`)까지 시스템 메시지에 붙입니다. 외부 자료를 읽은 턴에서 나온 기억은 확인 대기로 들어가, 사용자가 기억 창에서 확인하기 전에는 모델에 보내지 않습니다.
- 음성 상태는 한 줄기로 흐릅니다. 호스트 에이전트가 듣기 상태(대기, 듣는 중, 후속 대기, 음소거)와 소리 크기 측정값(초당 30번, 전체 크기와 16개 대역)을 IF-03으로 보내면, 백엔드의 음성 세션 서비스가 프라이데이의 일(생각, 말하기 등)과 합쳐 여덟 가지 상태를 정하고, 상태 전달 서비스가 화면 모드와 함께 사건 스트림 하나(`/voice-status/stream`)로 내보냅니다. 웹 서버가 그 스트림을 그대로 전하고(`/api/voice-status/stream`), 화면의 가운데 마크가 받아 그립니다.
- 소리 크기 측정값은 듣는 중의 마이크와 말하는 중의 스피커 것만 화면으로 갑니다. 그 밖의 상태에서 온 값은 백엔드가 버립니다. 받는 쪽이 느리면 지난 값은 버리고 가장 새 값만 보냅니다.
- 음성 턴은 이렇게 흐릅니다. 호스트 에이전트가 호출어 뒤의 말을 IF-03으로 넘기면(`voice.utterance.*`), 백엔드의 음성 턴 서비스가 음성 인식 서버(IF-07)로 글로 바꾸고 대화 서비스로 답을 만듭니다. 답은 문장이 나오는 대로 음성 합성 서버(IF-07)에서 소리로 바꿔 호스트 에이전트로 보내고(`speech.*`), 호스트 에이전트는 문장을 내기 시작할 때마다 알립니다. 백엔드는 그 알림으로 실제로 소리 낸 데까지만 기록합니다.
- 듣기 상태는 호스트 에이전트의 듣기 상태 기계(`agent/wake/listening_state.py`)가 정합니다. 장치도 연결도 모르는 계산이고, 마이크의 토막과 감지 결과를 받아 할 일(말 넘기기, 상태 알리기, 재생 멈추기)을 돌려줍니다. 호출어 전의 소리는 어디에도 남기지 않고 보내지도 않습니다. 마이크, 스피커, 호출어 감지, 말소리 감지는 약속(`agent/audio/ports.py`, `agent/wake/ports.py`)으로만 쓰고, 장치와 모델을 다루는 구현은 `agent/voice/assembly.py`가 설정대로 골라 넣습니다.
- 호출어("프라이데이")는 전용 모델 없이 가립니다. 말소리 감지(`agent/wake/silero_speech_detector.py`, Silero VAD)가 말의 시작을 알리면 호출어 감지기(`agent/wake/transcribing_wake_detector.py`)가 첫머리 1.5초쯤만 모아 이 프로세스 안의 작은 Whisper 모델(`agent/wake/whisper_phrase_recognizer.py`, CPU)로 한 번 받아 적고, 그 글이 호출어의 꼴(`agent/wake/wake_phrase.py`, `FRIDAY_AGENT_WAKE_FORMS`)로 시작하면 호출로 봅니다. 인식을 기다리는 동안 이어진 말이 잘리지 않게 그 말의 소리를 결과가 나올 때까지만 들고 있다가, 호출어였으면 호출어부터의 소리를 듣기 상태 기계에 함께 넘기고(`WakeHit`), 아니었으면 바로 버립니다. 호출만 했으면 응답음을 내고 그 뒤의 말을 기다리며, 명령을 한 숨에 이어 말했으면 응답음 없이 끝까지 듣습니다(VR-03). 그래서 백엔드가 받아 적은 글은 "프라이데이, 불 켜 줘"처럼 호출어로 시작할 수 있습니다.
- 소리 장치는 `agent/audio/sound_streams.py`가 sounddevice(PortAudio)로 엽니다. 마이크(`stream_microphone.py`)는 16kHz의 소리를 512표본씩 내주고, 토막이 한동안 오지 않으면 장치가 사라진 것으로 보고 다시 엽니다. 스피커(`stream_speaker.py`)는 버퍼에 쌓인 소리를 장치가 가져가는 방식이라 멈추라고 하면 바로 조용해지고, 낼 소리 없이 5초가 지나면 장치를 놓아줍니다. 프라이데이가 말하는 중에는 말소리가 아니라 호출어로 끼어드는 것이 기본입니다(`FRIDAY_AGENT_VOICE_BARGE_IN_ON_SPEECH`). 반향 제거가 이 PC의 스피커와 마이크에서 잘 듣는 것을 확인한 뒤에 말소리로도 끼어들게 켤 수 있습니다.
- 반향 제거(HST-AUD-03)는 소리 흐름에 끼웁니다(`agent/audio/echo_streams.py`가 `sound_streams.py`의 구현을 감쌈). 마이크와 스피커 어댑터는 그대로이고, 음성, 응답음, 알람음, 시험 소리처럼 스피커로 나가는 소리는 모두 견줄 소리가 됩니다. 엔진은 WebRTC의 소리 처리 모듈(AEC3)이고 livekit 꾸러미에 든 것을 `webrtc_echo_engine.py`에서만 부릅니다(통화 기능은 쓰지 않고 밖으로 나가는 연결도 없음). 엔진은 16kHz의 10ms 토막만 받고 스피커 쪽의 소리가 끊김 없이 들어와야 잘 지우므로, `echo_path.py`가 마이크의 토막을 다시 자르고(10ms 늦어짐), 스피커의 소리를 16kHz로 바꾸고(`resampler.py`), 스피커가 여럿이면 하나로 섞고, 조용한 동안에는 조용한 토막을 대신 넘깁니다. 스피커와 마이크 사이의 늦어짐은 엔진이 스스로 찾습니다. 엔진을 읽지 못하거나 도중에 말썽이면 마이크의 소리를 그대로 씁니다. `FRIDAY_AGENT_AUDIO_ECHO_CANCELLATION=false`로 끕니다.
- 음성을 만들지 못했을 때(VR-18): 백엔드의 말하기 서비스(`speech_service.py`)는 문장마다 한 번 다시 해 보고, 그래도 안 되면 그 말하기를 거기서 그치며 끝 표시에 실패를 실어 보냅니다. 호스트 에이전트의 재생 대기열(`agent/audio/speech_player.py`)은 받은 데까지 낸 뒤 말 대신 안내음(`failure_tone.py`, 높은 음에서 낮은 음으로 두 번)을 냅니다. 백엔드는 상태 스트림의 `speech_output` 사건으로 음성을 만들지 못하고 있음을 알리고, 주 화면의 알림 판(`web/src/features/notice`)이 카드를 띄웁니다. 다음에 음성을 만들면 카드는 사라집니다. 답의 글은 대화에 그대로 남습니다. 최소화·음성 모드에서는 안내음만 나고, 화면을 열면 카드와 답이 보입니다.
- 말하는 동안 다른 소리 낮추기(VR-17): 재생 대기열(`agent/audio/speech_player.py`)이 소리를 내기 시작한 때와 그친 때를 알리면, `sound_ducking.py`가 지금 소리를 내고 있는 다른 프로그램의 음량을 정해 둔 비율(기본 30퍼센트)로 낮추고 말이 끝난 뒤 0.5초쯤 기다렸다가 되돌립니다(말이 곧 이어지면 낮춘 채로 둠). 프로그램별 음량은 Windows의 소리 세션으로 다루며 `windows_program_volumes.py`에서만 부릅니다(기본 출력 장치의 세션만, 프라이데이 자신의 소리는 뺌). Windows는 프로그램별 음량을 기억하므로 낮춘 값을 `var/agent/ducked-volumes.json`(`ducking_state_file.py`)에 적어 두고, 낮춘 채로 에이전트나 그 프로그램이 꺼졌으면 다음에 띄울 때나 다음 말이 끝날 때 되돌립니다. 그 사이에 사용자가 음량을 손으로 바꿨으면(낮춰 둔 값과 다르면) 건드리지 않습니다. Windows가 아니면 하지 않습니다. 설정 창의 음성 탭에서 켜고 끄며(듣기 설정과 같은 길: `listening.set` 명령의 `lowers_other_sounds`, 백엔드의 `listening_settings_service.py`가 받아들인 값을 적어 두고 호스트 에이전트가 다시 붙으면 알려 줌), `FRIDAY_AGENT_AUDIO_DUCKING_ENABLED`는 처음 값입니다. 끄면 낮춰 둔 음량을 바로 되돌립니다.
- 끼어들기는 호스트 에이전트가 먼저 압니다. 프라이데이가 말하는 중에 호출어나 말소리가 들리면 재생을 멈추고 그 까닭을 알린 뒤 새 말을 넘깁니다. 화면의 정지 단추는 웹 서버를 거쳐 백엔드(`POST /voice-session/stop`)가 호스트 에이전트에 멈추라고 알립니다.
- 답을 다시 듣기(VR-13): "다시 말해 줘"와 "계속해"는 모델을 거치지 않고 음성 턴 서비스가 바로 다룹니다(가려내는 규칙은 `voice_phrases.py`의 `answer_command`, 무엇을 말할지는 `answer_replay.py`). 다시 듣기는 직전 답을 처음부터 그대로 말하고, 이어 듣기는 끼어들기나 정지로 끊긴 답을 끊긴 문장부터 말합니다. 말하기 서비스는 끊긴 말하기의 결과에 끊긴 문장부터 남은 문장을 실어 줍니다(`SpeechOutcome.resume`). 이어 들은 만큼 대화 기록의 끊긴 답도 고쳐 적고(`ConversationService.restore_cut_answer`), 끝까지 들으면 끊겼다는 표시를 지웁니다. 모델이 답을 다 만들기 전에 끊긴 답과, 끊긴 답이 없을 때의 "계속해"는 보통의 말처럼 모델에 넘깁니다. "더 자세히"와 "짧게"는 모델이 지시문(`answer_rules`)에 따라 직전 답을 다시 답합니다.
- 말하는 속도와 음량(VR-14, VR-16): 값은 정해 둔 단계 가운데 하나이고 settings 테이블에 둡니다(`backend/app/services/voice_output_service.py`, 단계는 `schemas/voice_output.py`). 말하기 서비스는 문장마다 지금의 값을 읽으므로 바꾸면 다음 문장부터 따릅니다. 속도는 합성 요청(`SynthesizeRequest.speed`)에 실어 음성 합성 서버가 맞추고(환경변수로 정한 기본 속도에 곱함), 음량은 백엔드가 받은 소리에 곱합니다(`pcm_gain.py`, 넘치는 값은 자름). 조용한 시간에는 고른 음량에 `FRIDAY_VOICE_QUIET_VOLUME_RATIO`를 곱해 작게 말하고 설정은 그대로 둡니다. 바꾸는 길은 둘입니다. 설정 창 음성 탭의 두 줄(`/settings/voice-output`)과, "천천히 말해 줘", "더 크게"에 한 단계씩 옮기는 도구 `set_speech_style`(`backend/app/tools/speech_tools.py`, 1등급). PC 전체의 소리 크기는 이 도구가 아니라 시스템 설정 도구가 바꿉니다.
- 글로 물은 답도 음성으로 듣기(VR-20): 설정 창의 음성 탭에서 켜면(같은 서비스의 `voice_output.reads_typed_answers`, 처음에는 꺼짐) 화면의 대화로 물은 턴의 사건을 `typed_answer_voice_service.py`가 그대로 화면으로 흘려보내면서 답의 문장을 말하기에 넣습니다(`routers/conversations.py`). 대화 기록은 화면의 답 그대로 남습니다. 턴을 시작할 때 호스트 에이전트가 붙어 있고 듣거나 답하는 중이 아닐 때만 읽고, 화면에서 답을 멈추거나 다음 질문을 보내면 읽던 것을 멈춥니다.
- 긴 답은 줄여서 말하기: 음성 턴은 답의 문장을 나오는 대로 말하지 않고 들고 있다가, 글 대답이 다 써진 뒤에 어떻게 말할지 정합니다(`backend/app/services/spoken_answer_service.py`). 소리 내어 읽을 글자 수(빈칸 빼고)가 `FRIDAY_VOICE_SUMMARY_MIN_CHARACTERS`(기본 100자, 20초쯤) 안이면 그대로 말하고, 넘으면 같은 자리의 모델이 한 번 더 두 문장쯤으로 줄인 말(`harness/context/spoken_summary.py`, 지시문 조각 `spoken_summary`)만 들려준 뒤 나머지는 화면에 있다고 알립니다. 화면과 대화 기록에는 글 대답 전체가 그대로 남고, 줄인 말이 도중에 끊겨도 기록을 줄이지 않습니다. 줄인 말을 `FRIDAY_VOICE_SUMMARY_TIMEOUT_SECONDS` 안에 받지 못하면 기준 길이 안의 앞 문장만 말합니다. 도구를 수행하기 전에 하는 말과 안내 문구는 줄이지 않고 바로 말합니다. "다시 말해 줘"에는 줄인 말을 다시 들려주고(`answer_replay.py`), 글로 물은 답을 읽을 때(VR-20)도 같은 길로 줄입니다. `FRIDAY_VOICE_SUMMARY_ENABLED`를 끄면 예전처럼 문장이 나오는 대로 끝까지 말합니다.
- 말씨: 프라이데이의 말은 격식체로 맺습니다("~습니다", "~하겠습니다", "~해 주십시오", "~습니까?"). 정해 둔 음성 안내(`backend/app/services/voice_phrases.py`, `schedule_notice_phrases.py`, `job_phrases.py`, `alarm_phrases.py`)와 승인을 묻는 말이 이 꼴이고, 모델의 답은 지시문 조각 `identity.v1.md`의 말씨 규칙이, 줄여 말하는 요약은 `spoken_summary.v1.md`가 같은 꼴로 맺게 합니다. 새 안내 문구도 "~어요", "~할게요", "~세요", "~까요?"로 맺지 않습니다.
- 민감한 값은 읽지 않기(VR-15): 말하기 서비스는 문장을 말할 차례에 넣을 때 민감한 값이 들었는지 봅니다(`harness/parsing/sensitive_text.py`의 `has_sensitive_value`). "비밀번호는 ○○"처럼 이름표 바로 뒤의 값과, 이름표가 없어도 모양으로 아는 값(접근 토큰, 긴 무작위 글자열, 주민등록번호, 카드 번호)을 찾습니다. 값이 든 문장은 통째로 읽지 않고, 읽지 않는 까닭을 말하기 하나에 한 번 말합니다(`NOTICE_SENSITIVE_HIDDEN`). 답, 알림, 승인을 묻는 말, 다시 듣기가 모두 같은 길을 지나므로 한곳에서 막습니다. 화면과 대화 기록에는 글이 그대로 남습니다. 한글로 풀어 쓴 값이나 이름표와 떨어진 문장에 홀로 있는 짧은 값은 가려내지 못합니다.
- 미리 합성한 안내(VR-02): 정해 둔 안내 문구(`voice_phrases.FIXED_NOTICES`, `alarm_phrases.FIXED_NOTICES`)는 백엔드가 뜬 뒤에 뒤에서 하나씩 합성해 Data Storage의 `speech/notices/<기준 음성의 꼬리표>/<문구의 해시>.wav`에 둡니다(`backend/app/services/notice_voice_service.py`). 음성 합성 서버에 닿지 못하면 `FRIDAY_VOICE_NOTICE_PREPARE_RETRY_SECONDS`마다 다시 해 보고, 기준 음성을 바꾸면 꼬리표가 바뀌어 새 목소리로 다시 만듭니다. 말하기 서비스는 음성을 두 번 해도 만들지 못했을 때 그 글이 정해 둔 안내면 미리 만든 소리를 지금의 음량으로 내고, 아니면 안내음과 화면 표시로 넘어갑니다(VR-18). 최소 모드에서는 GPU로 도는 음성 인식 서버와 음성 합성 서버가 내려가 있으므로, 음성 턴 서비스가 운영 모드를 읽어(`operating_mode_reader.py`) 말을 알아듣지 못했거나 대화 모델이 없을 때 "지금은 다른 프로그램에 GPU를 양보하고 있어서…"라고 까닭을 말합니다.
- 화면 모드(최소화·음성, 최대화)는 화면의 단추와 호스트 에이전트(트레이, 말) 양쪽에서 바꿀 수 있고, 어느 쪽에서 바뀌어도 같은 스트림으로 모든 화면에 알립니다. 첫 설정을 마치기 전에는 최대화로 시작하고, 마친 뒤에는 첫 설정의 "자동 시작" 단계에서 고른 모드(settings의 `display.start_mode`, 기본은 최소화·음성)로 시작합니다. 호스트 에이전트는 이 모드에 맞춰 창을 띄우고 감춥니다(아래).
- 말로 화면을 다루기(UI-13, UI-17, VO-08): 대화 모델이 쓰는 도구 세 개(`backend/app/tools/display_tools.py`)가 있습니다. `set_screen_mode`는 화면 모드를 바꾸고, `show_window`는 최대화 모드로 연 뒤 상태 스트림의 `window` 사건으로 주 화면에 기능 창을 열거나 닫으라고 알리며(주 화면의 `features/hud/lib/windowCommand.ts`가 읽음. 남겨 두지 않는 알림이라 나중에 연 화면은 따르지 않음), `set_listening`은 호스트 에이전트의 명령 `voice.set_muted`(`agent/voice/listening_control.py`)로 듣기를 끄고 켭니다. 듣기를 끄면 말을 듣지 못하므로 다시 켜는 것은 음소거 단축키, 트레이 아이콘, 글로 한 요청으로만 됩니다. 셋 다 1등급이라 승인 없이 수행합니다. 네 번째 도구 `quit_friday`는 "프라이데이 종료"를 받아 호스트 에이전트의 명령 `friday.quit`(`agent/link/quit_control.py`)으로 트레이의 "종료"와 같이 작업 실행기에 끝내 달라고 청합니다. 끝낸다는 답을 들려줄 수 있게 명령에는 바로 답하고 8초 뒤에 청합니다. 끈 뒤에는 말로 다시 켤 수 없으므로 2등급(승인)입니다. 이 도구가 없을 때 "프라이데이 종료"가 PC 전원 도구(`control_power`)로 가서 PC가 꺼졌으므로, 두 도구의 설명이 서로를 가리킵니다. 프라이데이를 다시 시작하는 기능은 없어서, "프라이데이 재시작"에는 할 수 없다고 답하게 합니다. 창 배치(`arrange_window`)의 설명도 프라이데이 자신의 화면은 `set_screen_mode`로 다루라고 적고, 창 이름에 프라이데이를 적었거나 이름 없이 "프라이데이 최대화"처럼 말한 호출은 승인 전에 돌려보냅니다(`Tool.mismatch`, 프라이데이를 가리키는 말은 `backend/app/tools/friday_names.py`). 프라이데이 화면을 다른 모니터로 옮기는 것("프라이데이 화면 2번 모니터로")은 `move_friday_screen`이 설정 창 화면 탭의 "마크를 띄울 모니터"(`display_options_service.py`)를 바꿔서 합니다(1등급).
- 창 하나하나 다루기(PC-07): `arrange_window`는 창 하나를 최소화, 최대화, 원래 크기로 하거나, 화면의 반(왼쪽, 오른쪽, 위쪽, 아래쪽)이나 사분의 일, 가운데로 옮기거나, 다음, 이전, 몇 번 모니터로 옮깁니다(`agent/control/app_manager.py`, 자리의 셈은 `window_layout.py`). 모니터 번호는 1이 주 모니터이고, 번호와 다른 배치를 함께 주면 그 모니터로 옮긴 뒤 거기서 그렇게 둡니다. 한 프로그램의 창이 여럿이면 `window`에 창의 제목에 든 말을 적어 고르고, 없으면 그 프로그램의 맨 앞의 창에 한 뒤 다른 창의 제목을 결과에 적어 다시 고르게 합니다. 고르지 못하면 `which_window`로 후보 창의 제목을 돌려줍니다. `list_programs`도 창이 여럿인 프로그램은 창마다의 제목을 보입니다. 작은 모델이 `window`에 프로그램 이름을 적으면 제목에서 찾지 못했을 때 프로그램 이름으로 다시 찾고, 모니터 번호 칸에 적은 "second", "2번", "previous_monitor" 같은 말은 형식 검증 전에 `Tool.normalize`가 바로잡습니다.
- 프라이데이의 Chrome(WB-06): 읽기용과 조작용 Chrome 모두 `launch_options`(`backend/app/adapters/playwright_web_browser.py`)로 샌드박스를 켜고 띄웁니다(Playwright의 기본은 `--no-sandbox`). 조작용 창은 사용자의 Chrome과 다른 전용 프로필(`var/browser-profile`)을 쓰고 사용자의 로그인을 옮기지 않습니다. 옮기면 프라이데이가 사용자의 모든 계정으로 움직일 수 있게 되기 때문입니다. 대신 설정 창 시스템 탭의 "프라이데이 브라우저 · 로그인 창 열기"가 BFF(`/api/browser/window`)와 백엔드(`POST /browser/window`, `browser_window_service.py`)를 거쳐 로그인 창을 띄우고, 사용자가 필요한 사이트에만 직접 로그인해 둡니다(전용 프로필이라 남습니다). 구글처럼 원격 조작하는 브라우저의 로그인을 받지 않는 사이트가 있어, 로그인 창은 조작하던 창을 닫고 같은 프로필로 원격 조작 없이 띄운 평범한 Chrome입니다(`backend/app/adapters/sign_in_chrome.py`). 그 창이 열려 있는 동안 조작용 창은 뜨지 않고 까닭을 알리며, 사용자가 창을 닫으면 로그인 상태로 다시 조작합니다. 조작 흔적을 숨겨 사이트의 검사를 속이지는 않습니다.
- 조작용 창에서 누르거나 넣지 못하면(가려짐 등) 페이지를 다시 읽어 새 번호와 함께 실패를 돌려줍니다(`browser_tools.py`의 `_failure_with_fresh_page`, 결과는 `shows_page`로 외부 내용으로 셉니다). 실패한 뒤 번호를 잊으므로 다시 읽지 않으면 모델이 옛 번호를 짐작해 거듭 실패하기 때문입니다. 다른 주소로 가는 링크가 유튜브의 미리보기 영상처럼 다른 것에 가려졌으면, 가린 것이 아니라 그 링크 자체에 누르기를 보냅니다(`playwright_operated_browser.py`). 단추나 입력 칸은 그대로 실패로 둡니다.
- 옮긴 창의 자리(UI-17): 메뉴와 기능 창을 끌거나 화살표 키로 옮기면 그 자리를 창마다 기억합니다. 웹은 BFF(`/api/settings/window-positions`)로, 백엔드의 창 자리 서비스(`window_position_service.py`)는 settings 테이블의 `hud.window_positions`에 적습니다(브라우저 저장소는 표시 창에서 남는다고 믿을 수 없어서). 자리는 주 화면의 틀을 기준으로 한 CSS 픽셀이고, 창의 이름은 `shared/domain/display.py`의 `FLOATING_WINDOW_NAMES`만 받습니다. 주 화면의 `features/hud/hooks/useWindowPositions.ts`가 한 번 읽어 창마다 `useWindowDrag`의 `saved`와 `onSettle`로 넘기고, 기억해 둔 자리가 지금 화면 밖이면 띄울 때만 안으로 맞춥니다(적어 둔 값은 그대로). 설정 창 화면 탭의 "처음 자리로"가 모든 창의 기억을 한꺼번에 지웁니다.
- 막의 투명도(UI-12): 화면 모드마다의 막의 투명도(50~100퍼센트, 처음 값은 최소화·음성 모드 80, 최대화 모드 86)는 화면 설정(`ui_settings_service.py`, settings 테이블의 `ui.veil_minimized`, `ui.veil_maximized`)에 테마와 함께 둡니다. 바뀌면 상태 스트림의 `ui_settings` 사건으로 열려 있는 모든 화면(주 화면, 상태 표시 화면)에 닿고, `common/theme/ThemeProvider.tsx`가 `<html>`의 CSS 변수(`--frd-mark-film-alpha`, `--frd-film-alpha`)로 입혀 토큰의 처음 값을 덮습니다. 설정 창의 미는 칸은 미는 동안 이 화면에만 입혀 보고 손을 뗄 때 저장합니다.
- 표시 창의 설정(UI-12): 전체 화면 프로그램 위에 띄울지, 막과 마크의 창을 화면 캡처에 넣을지, 마크를 띄울 모니터(주 모니터, 모니터 2)는 호스트 에이전트가 쥐고 있습니다(`agent/status/display_director.py`). 백엔드는 듣기 설정과 같은 길로 묻고 바꿉니다: 명령 `display.options.status`와 `display.options.set`(`shared/protocol/host_display.py`, `agent/status/display_options_control.py`), `display_options_service.py`, `GET`·`PUT /settings/display`. 받아들인 값만 settings 테이블(`display_options.*`)에 적어 두었다가 호스트 에이전트가 다시 붙을 때 알리고, 환경변수(`FRIDAY_AGENT_DISPLAY_*`)의 값은 처음 값입니다. 바꾸면 창을 다시 만들지 않고 따릅니다: 화면 캡처는 열려 있는 창에 그대로 입히고, 모니터 2를 고르면 모니터의 순서를 바꿔 읽어 마크와 프라이데이 화면이 둘째 모니터로, 보조 모니터의 판이 주 모니터로 갑니다(모니터가 하나뿐이면 주 모니터).
- 눈으로 봐야 할 내용(UI-12, VR-05): 말로 한 답에 소리 내어 읽지 않는 내용(코드 블록, 표, 그림, 인터넷 주소, 네 줄부터의 목록: `harness/parsing/speech_text.py`의 `has_visual_content`)이 있거나, 민감한 값이라 읽지 않은 문장이 있거나, 읽을 것이 하나도 없으면 눈으로 봐야 할 내용으로 봅니다. 음성 턴(`voice_turn_service.py`)은 답을 다 만들었을 때 화면에 적어 두었다고 말하고, 화면 표시 서비스(`display_service.py`의 `show_visual_content`)를 부릅니다. 설정 창의 화면 탭에서 고른 값(settings 테이블의 `display.visual_content`, `GET`·`PUT /display/visual-content`)이 "최대화 모드로 바꿔 보여 줌"(처음 값)이면 최소화·음성 모드를 최대화 모드로 바꾸고, "모드는 두고 말로 알림"이면 그대로 둡니다. 이렇게 스스로 바꾸는 모드에는 `display.set_mode`의 `is_automatic`을 실어 보내고, 호스트 에이전트는 화면을 독점하는 프로그램이 앞에 있고 그 위에 띄우지 않기로 했으면 따르지 않고 지금의 모드를 다시 알립니다.
- 상태 표시와 긴급 정지(`agent/status/`, HST-STAT)는 트레이와 전역 단축키로 시킨 일을 처리합니다. 눌러서 부르기, 음소거 켜고 끄기, 긴급 정지, 화면 모드 바꾸기의 네 가지이고, 단축키는 `FRIDAY_AGENT_STATUS_HOTKEY_…`로 정합니다(키의 꼴은 `shared/domain/hotkey.py`, 긴급 정지는 비워 둘 수 없고 같은 키를 두 번 쓸 수 없습니다). 음소거와 긴급 정지는 호스트 에이전트가 혼자 처리해 백엔드나 모델이 멈춰 있어도 듣습니다(NF-11). 긴급 정지는 프라이데이의 마우스와 키보드 입력의 출구(`agent/control/input_exit.py`)를 잠깐 막고(`FRIDAY_AGENT_STATUS_STOP_BLOCK_SECONDS`), 스피커를 멈추고, 넘기던 말을 버린 뒤, 백엔드에 알려(`voice.stop`) 하던 답도 화면의 정지 단추와 같은 길로 멈추게 합니다. 트레이가 화면과 같은 상태를 보이도록 백엔드(`backend/app/services/host_status_service.py`)는 호스트 에이전트가 붙을 때와 바뀔 때마다 음성 상태(`voice.state`)와 화면 모드(`display.set_mode`)를 알려 줍니다. 연결이 끊겼거나 음소거일 때는 호스트 에이전트가 아는 것으로 보입니다. 트레이 아이콘과 단축키는 약속(`agent/status/ports.py`)으로만 쓰고 Windows의 구현을 조립(`agent/status/assembly.py`)에서 고릅니다. 다른 운영체제에서는 구현이 없어 이 부분이 뜨지 않습니다.
- 트레이 아이콘(`agent/status/pystray_tray.py`, pystray)은 상태마다 그림(`tray_image.py`, 화면의 마크처럼 고리 하나)과 풍선 글을 바꾸고, 메뉴에 상태 줄, 최대화 모드 열기, 음소거, 종료를 둡니다. 메뉴의 글은 `tray_labels.py`에 한국어와 영어로 있고 `FRIDAY_LOCALE`을 따릅니다. "종료"는 호스트 에이전트가 IF-08로 작업 실행기에 청하고(`scheduler.quit`), 작업 실행기는 종료 신호를 받았을 때와 같은 순서로 모두 내립니다. 전역 단축키(`agent/status/windows_hotkeys.py`)는 스레드 하나가 Windows에 등록하고 눌린 것을 받습니다. 단축키를 바꿀 때는 새 키를 먼저 잡은 뒤에 옛 키를 놓아(`hotkey_table.py`), 다른 프로그램이 쓰는 키면 옛 키가 그대로 남습니다.
- 듣기 설정(UI-06): 설정 창 음성 탭의 호출어 감도와 대답한 뒤 이어서 듣는 시간은 호스트 에이전트가 쓰는 값입니다. 웹은 BFF(`/api/settings/listening`)로, 백엔드의 듣기 설정 서비스(`listening_settings_service.py`)는 IF-03의 명령(`listening.status`, `listening.set`, `shared/protocol/host_listening.py`)으로 호스트 에이전트에 묻고 바꿉니다. 호스트 에이전트(`agent/voice/listening_settings_control.py`)는 다시 뜨지 않고 감도를 말소리 감지기 두 개의 문턱에(`shared/domain/listening.py`의 `speech_threshold`: 환경변수의 문턱이 "보통"이고 높음은 0.15 낮게, 낮음은 0.15 높게), 이어서 듣는 시간을 듣기 상태 기계에 입힙니다. 설정 창은 감도 대신 문턱을 0.20~0.80 사이의 숫자로 고르고(`speech_threshold`, 세 단계와 같으면 그 이름을 붙여 보입니다), 호출어 일치(`wake_match`: 엄격은 `FRIDAY_AGENT_WAKE_FORMS`와 똑같아야, 보통과 너그러움은 자모가 하나나 둘 달라도 받아들임, `agent/wake/wake_phrase.py`)를 고릅니다. 일치의 처음 값은 `FRIDAY_AGENT_WAKE_MATCH`(기본 strict)입니다. 감도를 골랐어도 받아들인 문턱을 `listening.speech_threshold`에 적어 두고, 다시 알릴 때는 이 숫자가 감도보다 앞섭니다. 호스트 에이전트가 받아들인 값만 settings 테이블(`listening.*`)에 적고, 호스트 에이전트가 다시 붙을 때마다 적어 둔 값을 알려 줍니다. 승인의 대답을 기다리는 시간은 권한 탭에 있습니다.
- 설정 창의 단축키 탭(UI-19)은 단축키를 보고 바꿉니다. 웹은 BFF(`/api/settings/hotkeys`)를 거쳐 백엔드(`backend/app/services/hotkey_settings_service.py`, `GET/PUT /settings/hotkeys`)에 청하고, 백엔드는 호스트 에이전트에 제어 명령(`shared/protocol/host_hotkeys.py`의 `hotkeys.status`, `hotkeys.set`)을 보냅니다. 호스트 에이전트(`agent/status/hotkey_control.py`)가 새 키를 Windows에 등록해 보고, 잡지 못했거나 다른 일에 이미 쓴 키면 바꾸지 않은 채 지금의 키를 답합니다. 백엔드는 호스트 에이전트가 잡은 키만 설정(`hotkeys.<일>`)에 적어 두고, 호스트 에이전트가 다시 붙을 때마다 적어 둔 키를 알려 줍니다. 그래서 환경변수의 단축키는 처음의 값이고 설정 창에서 바꾼 값이 그 위에 덮입니다. 긴급 정지 단축키는 없앨 수 없습니다.
- 표시 창(HST-STAT-04~06)은 호스트 에이전트가 띄웁니다. 상태 패널이 트레이를 고칠 때마다 `agent/status/display_director.py`가 떠 있어야 할 창을 정합니다(`display_plan.py`, 계산만 함). 프라이데이 화면은 주 모니터 전체의 창 하나이고 최대화 모드에서만 보입니다. 상태 표시 화면은 모니터마다 하나이고 부른 동안에만 보이며, 주 모니터에는 막과 마크(`/overlay`), 나머지에는 막만(`/overlay?view=veil`) 그립니다. 최대화 모드에서는 주 모니터의 막과 마크를 프라이데이 화면이 그리므로 겹쳐 띄우지 않습니다. 화면을 독점하는 프로그램이 앞에 있으면(`windows_fullscreen.py`) 최소화·음성 모드의 막과 마크를 띄우지 않고, 모니터의 구성은 간격을 두고 다시 읽어 맞춥니다. 화면 모드를 백엔드에서 듣기 전에는 프라이데이 화면을 띄우지 않습니다. 창을 그리는 도구(WebView2를 DirectComposition으로 직접 합성)는 프로그램의 주 스레드를 잡으므로 자식 프로세스(`python -m agent.status.display_host`)가 띄웁니다. 호스트 에이전트(`display_process.py`)는 떠 있어야 할 창의 목록을 표준 입력으로 한 줄씩 보내고(`display_messages.py`), 자식은 떠 있는 창을 거기에 맞춥니다. 자식이 죽어도 마이크, 단축키, 긴급 정지는 그대로이고 간격을 두고 다시 띄웁니다. 창은 주소를 한 번만 여므로 웹 서버가 뜬 것을 확인한 뒤에 만듭니다(`web_ready.py`). 창이 여는 주소에는 화면 토큰이 실려 있어 실행 방법이 아니라 표준 입력으로만 넘기고 로그에 남기지 않습니다. 상태 표시 화면의 창은 늘 위에 있고, 클릭과 키 입력을 아래 창으로 넘기고, 포커스를 가져가지 않고, 화면 캡처에 찍히지 않습니다(`webview2_windows.py`). 프라이데이 화면은 창 안에서 열릴 때(`/?view=window`) 문서의 바탕을 비워 뒤의 창이 막 너머로 비칩니다. 프라이데이 화면의 창은 판, 기능 창, 단추가 놓인 자리에서만 입력을 받고 그 밖의 클릭은 아래 창으로 넘깁니다(UI-15). 어디가 판인지는 화면만 알기에, 화면이 입력을 받는 자리(`data-solid`를 붙인 뿌리와 그 밖의 단추)를 재어 창이 내놓은 함수로 알립니다(`web/src/common/lib/solidRegions.ts`, `useSolidRegionReport`). 창을 띄운 쪽은 마우스의 자리를 0.03초마다 살펴 판 밖이면 창이 클릭을 넘기게 바꿉니다(`solid_regions.py`의 `InputGate`와 `GateBoard`는 계산만 함). 마우스 단추를 누른 동안에는 바꾸지 않고, 화면이 5초 넘게 알리지 않으면 창 전체가 입력을 받습니다. 아래 창을 눌러도 판이 가려지지 않게 이 창은 늘 위에 둡니다. `FRIDAY_AGENT_DISPLAY_CLICK_THROUGH_ENABLED=false`면 앞서처럼 창 전체가 입력을 받고 늘 위에 두지 않습니다. 모니터가 둘 이상이면 주 모니터 다음의 모니터에 보조 모니터의 화면(`/?view=side`, 프라이데이 화면의 토큰)을 최대화 모드에서 띄웁니다(UI-11). 무엇을 띄울지(작업과 활동 기록의 판, 조작 중인 창의 표시만, 띄우지 않음)는 설정 창의 화면 탭에서 고르고, 백엔드의 화면 표시 서비스가 settings 테이블(`display.secondary_view`)에 두었다가 화면 모드와 함께 호스트 에이전트에 알립니다(`display.set_mode`의 `secondary`). 띄우지 않기로 했거나 판 밖의 클릭을 넘기지 못하게 꺼 둔 때에는 그 창을 만들지 않습니다.
- 판마다 따로 띄우는 창(UX-01~03): 처음 값(`FRIDAY_AGENT_DISPLAY_PANEL_WINDOWS_ENABLED=true`)에서는 주 모니터를 덮는 프라이데이 화면의 창 하나 대신 판과 기능 창을 저마다 작은 창으로 띄웁니다(`display_plan.py`의 `WindowKind.PANEL`, 이름은 `shared/domain/display.py`의 `PANEL_WINDOW_IDS`: 시스템, 최근 수행, 대화, 메뉴 단추, 알림, 메뉴와 기능 창, 첫 설정). 창마다 웹의 `/?view=panel&id=<이름>`을 열고(`features/hud/components/panel-screen/PanelScreen.tsx`), 그 화면이 내용의 크기와 처음 자리, 기억해 둔 자리를 창을 띄운 쪽에 알립니다(`window.pywebview.api.set_window_frame`, `common/hooks/useHostWindowFrame.ts`). 크기가 0이면 창을 감춥니다. 자리는 표시 창 프로세스가 정합니다(`agent/status/panel_layout.py`, 계산만 함): 옮긴 창은 기억한 자리(모니터 전체를 잇는 좌표의 물리 화소, 화면 밖이면 안으로 맞춤)에, 옮기지 않은 창은 처음 자리에 두고 같은 줄의 창은 위에서 아래로 쌓습니다. 끌 수 있는 자리(제목 줄, `data-window-drag`)는 화면이 알리고(`set_drag_regions`) 창이 그 자리의 누름을 가로채 직접 옮기며(배율이 다른 모니터로 넘어가면 크기를 다시 맞춤), 놓은 자리를 화면에 알려 줍니다(`fridayhost` 사건의 `window_moved`). 화면은 그 자리를 BFF(`/api/settings/window-places`)로 백엔드의 `hud.window_places`에 적습니다(한 화면 안의 CSS 픽셀인 `hud.window_positions`와 따로 둠). 화살표 키는 `nudge_window`로 옮깁니다. 창을 늘 다른 창 위에 둘지는 표시 창의 설정(`panels_on_top`, 화면 탭)입니다. 최대화 모드에서 마크는 주 모니터의 상태 표시 화면이 가운데에 그리고, 막은 부른 동안에만 깝니다. 창이 여럿이라 상태 흐름(SSE)은 한 창만 열어 나머지에 나눠 주고(`common/services/sharedEventStream.ts`, BroadcastChannel과 Web Locks), 창 사이에 알릴 것(열린 기능 창, 넓힌 대화 판, 글로 한 말, 첫 설정이 떠 있는지)은 `common/lib/windowBus.ts`로 주고받습니다. `FRIDAY_AGENT_DISPLAY_PANEL_WINDOWS_ENABLED=false`면 아래의 창 하나짜리 방식으로 돕니다. 브라우저로 여는 주 화면(`/`)은 전처럼 한 화면에 모두 그립니다.
- IF-02(웹 서버 → 백엔드)와 IF-03(호스트 에이전트 ↔ 백엔드)은 연결마다 다른 서비스 토큰을 씁니다.
- 로그인은 없습니다. 모든 포트는 127.0.0.1에만 열고, 웹 서버는 Host와 출처를 확인합니다. 여기에 더해 프라이데이가 띄운 창만 화면과 API를 쓰도록 화면 토큰을 확인합니다(NF-08). 작업 실행기(`scheduler/watch/screen_tokens.py`)가 뜰 때마다 토큰 두 개를 만들어 웹 서버와 호스트 에이전트에만 환경변수로 주고, 창은 열 때 한 번 토큰을 내(`/api/screen-session`) 쿠키를 받습니다. 웹 서버는 모든 요청에서(`web/src/proxy.ts`), API에서는 한 번 더(`common/server/localApi.ts`) 쿠키를 확인합니다(`common/server/screenAccess.ts`). 프라이데이 화면의 토큰은 화면과 모든 API를 쓰고, 상태 표시 화면의 토큰은 막과 마크의 화면과 상태 스트림만 읽습니다. 정적 파일과 상태 점검은 열어 둡니다. `FRIDAY_WATCH_SCREEN_TOKENS_ENABLED=false`이거나 웹 서버를 따로 띄우면 토큰을 확인하지 않습니다.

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
| 설치 도구(`deploy`)는 `shared`만 가져다 쓰고, 실행 프로그램과 라이브러리는 `deploy`를 import하지 않습니다. | `tests/architecture` |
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
  assembly.py    본체의 부분들(감시, GPU 관리자, 음성 서버 관리자, GPU 메모리 감시, 작업 큐 등)을 설정으로 조립하고 함께 돌림
  watch/         프로세스 감시(등록부, 재시작 정책, 감시기)
  gpu/           GPU 관리자(자리 배정에 맞춰 추론 서버를 올리고 내림, 시험 적재, GPU 메모리를 재서 백엔드에 알림, 양보할 프로그램이 켜져 있는 동안 운영 모드를 바꿈), 음성 서버 관리자(운영 모드에 맞춰 음성 인식 서버와 음성 합성 서버를 올리고 내림)
  jobs/          작업 큐(집어 가기, 살아 있다는 알림, 취소, 멈춘 작업 되돌리기)
    model_import/  모델 가져오기 처리기(내려받기, GGUF 머리 읽기, 프로필 고르기, 대화 시험)
agent/
  link/          백엔드와의 연결
  audio/         마이크와 스피커의 약속과 구현(소리 흐름), 음성 재생 대기열, 소리 크기 측정값 계산, 알람음과 호출 응답음
  wake/          호출어와 말소리 감지의 약속과 구현(Silero VAD, 첫머리를 받아 적는 호출어 감지기), 말의 시작과 끝 정하기, 듣기 상태 기계
  voice/         음성 대화(장치, 듣기 상태, 백엔드 연결을 잇는 자리), 설정대로 장치와 모델을 골라 조립하는 자리
engines/
  runtime.py     엔진 하나를 올리고 요청을 한 번에 하나씩 넘기는 실행기
  health.py, errors.py  상태 확인 경로(`/health`), 오류 응답
  serve.py       앱을 띄우고, 모델을 올리지 못하면 서버를 내려 종료 코드로 알림
  stt/           음성 인식 서버(약속, 서비스, 경로, 앱), Whisper 엔진(faster-whisper), 실행 진입점
  tts/           음성 합성 서버(약속, 서비스, 경로, 앱), CosyVoice 2 엔진과 그 작업자 프로세스, 기준 음성을 만드는 명령, 실행 진입점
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
  backup/        백업 파일(zip) 읽고 쓰기, pg_dump와 pg_restore 어댑터, 복원 명령
deploy/
  step.py, catalog.py  설치 단계의 약속과 실행기, 단계의 목록(설치와 설치 뒤 점검이 같은 목록을 씀)
  steps/         단계 하나하나(준비물, .env와 비밀 값, 웹 빌드, DB, 저장 폴더, 자동 시작, 깨우기 타이머)
  commands.py, postgres_admin.py  바깥 프로그램을 부르는 한 곳, PostgreSQL에 계정과 데이터베이스를 만드는 어댑터
  windows/       install.ps1, 작업 스케줄러(schtasks)와 전원 설정(powercfg) 어댑터
  package/       설치 파일 만들기(`python -m deploy.package`): 런타임 패키지를 모으고 Inno Setup으로 묶음. 설치된 프라이데이에는 담지 않음
  windows/launcher/, windows/installer/  Friday.exe의 소스(C#), 설치 스크립트(friday.iss), 설치 시험(smoke_test.ps1)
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
| MCP 서버 | 코드를 고치지 않습니다. 도구 창의 MCP 서버 탭에서 실행 명령을 적어 더하고, 도구마다 쓸지와 등급을 정합니다. 서버에 넘겨줄 값은 백엔드를 띄우는 환경에 두고 그 환경변수의 이름만 적습니다. 다른 전송 방식을 더하려면 `backend/app/ports/mcp.py`의 약속을 따르는 어댑터를 더합니다. |
| 지시문 | `harness/prompts/pieces/`에 새 버전 파일을 더하고, 실행 명세에서 버전을 바꿉니다. |
| 소리 장치, 호출어와 말소리 감지 | `agent/audio/ports.py`, `agent/wake/ports.py`의 약속을 따르는 구현을 더하고 `agent/voice/assembly.py`에서 고릅니다. 듣기 상태와 재생 대기열은 그대로 씁니다. 호출어의 전용 모델을 만들면 `WakeWordDetector`의 구현만 바꿉니다(호출어가 끝나자마자 알리는 감지기는 `WakeHit`을 비워서 냅니다). |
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
