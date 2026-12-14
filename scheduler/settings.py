"""
@file settings.py
@description 작업 실행기 — 본체(EU-04)가 읽는 설정 묶음을 한데 모읍니다.
@module scheduler.settings
"""

from dataclasses import dataclass

from shared.config.settings import (
    AlarmSettings,
    AppSettings,
    AutoScoreSettings,
    BackendEndpointSettings,
    BackupSettings,
    DatabaseServerSettings,
    DatabaseSettings,
    EngineLinkSettings,
    FeedbackSettings,
    GpuSettings,
    InferenceServerSettings,
    JobQueueSettings,
    LoggingSettings,
    ScheduleClockSettings,
    SchedulerAgentLinkSettings,
    SpeechLinkSettings,
    SpeechServerSettings,
    StartupSettings,
    StorageSettings,
    SttEngineSettings,
    TtsEngineSettings,
    WakeSettings,
    WatchSettings,
    WebEndpointSettings,
)


@dataclass(frozen=True)
class SchedulerSettings:
    """
    작업 실행기 본체가 쓰는 설정 묶음.

    @param app: 실행 환경과 표시 언어
    @param logging: 로그 설정
    @param watch: 프로세스 감시의 주기와 재시작 정책
    @param web_endpoint: 웹 서버(EU-01)의 주소
    @param backend_endpoint: 백엔드(EU-02)의 주소
    @param database: PostgreSQL 접속 정보(IF-12). 작업 큐와 자리 배정을 읽습니다.
    @param storage: Data Storage의 루트 위치
    @param jobs: 작업 큐를 살피는 간격과 내려받기의 제한
    @param schedules: 예약 시계가 살피는 간격과 놓친 것으로 치는 기준
    @param alarm: 알람이 울리는 방식
    @param wake: 예약의 시각에 PC를 깨우는 방식
    @param agent_link: 호스트 에이전트의 연결을 받는 주소와 서비스 토큰(IF-08)
    @param inference_server: 대화·시각 추론 서버를 띄우는 방법
    @param engine_link: 추론 서버의 주소와 포트(IF-06)
    @param gpu: GPU 메모리 예산
    @param speech_servers: 음성 인식 서버를 띄우고 지켜보는 방법
    @param speech_link: 음성 서버의 주소와 포트(IF-07)
    @param stt: 음성 인식 서버의 설정. GPU를 쓰는지 볼 때만 씁니다.
    @param tts: 음성 합성 서버의 설정. CosyVoice가 설정됐는지 볼 때만 씁니다.
    @param feedback: 학습 데이터를 모을지의 초기값(TR-13)
    @param auto_score: 쉬는 시간에 자동 점수를 매기는 방식(TR-10)
    @param backup: 백업을 만드는 방식(NF-19)
    @param startup: 뜰 때 하는 준비(DB의 변경 이력 올리기)
    @param database_server: 프라이데이가 직접 띄우고 내리는 내장 PostgreSQL. 함께 설치된 것이 없으면 쓰지 않습니다.
    """

    app: AppSettings
    logging: LoggingSettings
    watch: WatchSettings
    web_endpoint: WebEndpointSettings
    backend_endpoint: BackendEndpointSettings
    database: DatabaseSettings
    storage: StorageSettings
    jobs: JobQueueSettings
    schedules: ScheduleClockSettings
    alarm: AlarmSettings
    wake: WakeSettings
    agent_link: SchedulerAgentLinkSettings
    inference_server: InferenceServerSettings
    engine_link: EngineLinkSettings
    gpu: GpuSettings
    speech_servers: SpeechServerSettings
    speech_link: SpeechLinkSettings
    stt: SttEngineSettings
    tts: TtsEngineSettings
    feedback: FeedbackSettings
    auto_score: AutoScoreSettings
    backup: BackupSettings
    startup: StartupSettings
    database_server: DatabaseServerSettings


def load_scheduler_settings() -> SchedulerSettings:
    """
    환경변수에서 작업 실행기 설정을 읽고 검증합니다.

    @returns: 검증된 설정 묶음
    """
    return SchedulerSettings(
        app=AppSettings(),
        logging=LoggingSettings(),
        watch=WatchSettings(),
        web_endpoint=WebEndpointSettings(),
        backend_endpoint=BackendEndpointSettings(),
        database=DatabaseSettings(),
        storage=StorageSettings(),
        jobs=JobQueueSettings(),
        schedules=ScheduleClockSettings(),
        alarm=AlarmSettings(),
        wake=WakeSettings(),
        agent_link=SchedulerAgentLinkSettings(),
        inference_server=InferenceServerSettings(),
        engine_link=EngineLinkSettings(),
        gpu=GpuSettings(),
        speech_servers=SpeechServerSettings(),
        speech_link=SpeechLinkSettings(),
        stt=SttEngineSettings(),
        tts=TtsEngineSettings(),
        feedback=FeedbackSettings(),
        auto_score=AutoScoreSettings(),
        backup=BackupSettings(),
        startup=StartupSettings(),
        database_server=DatabaseServerSettings(),
    )
