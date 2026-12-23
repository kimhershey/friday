"""
@file assembly.py
@description 음성 대화 — 설정대로 소리 장치, 감지기, 호출어 인식기를 만들어 음성 대화를 조립합니다.
@module agent.voice.assembly

장치와 모델을 다루는 구현을 고르는 자리는 여기 하나입니다. 소리 장치를 다루는 프로그램이 없거나
말소리 감지 모델을 읽지 못하면 음성 없이 돌도록 None을 돌려줍니다(PC 제어는 그대로 합니다).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from agent.audio.device_control import AudioDeviceControl
from agent.audio.ducking_state_file import DuckingStateFile
from agent.audio.echo_path import EchoPath
from agent.audio.echo_streams import EchoCancellingStreams
from agent.audio.failure_tone import build_failure_tone
from agent.audio.ports import EchoEngine, ProgramVolumes
from agent.audio.sound_ducking import SoundDucker
from agent.audio.sound_streams import PortAudioStreams, SoundSystem, has_sound_library
from agent.audio.stream_microphone import StreamMicrophone
from agent.audio.stream_speaker import StreamSpeaker
from agent.audio.wake_tone import build_wake_tone
from agent.audio.webrtc_echo_engine import build_echo_engine
from agent.audio.windows_program_volumes import build_program_volumes
from agent.settings import AgentSettings
from agent.voice.listening_settings_control import ListeningSettingsControl
from agent.voice.voice_session import VoiceLink, VoiceSession, build_listening_rules
from agent.wake.silero_speech_detector import (
    VAD_SAMPLE_RATE,
    WINDOW_SAMPLES,
    SileroSpeechDetector,
    SileroSpeechModel,
    SpeechModelError,
    bundled_model_path,
)
from agent.wake.transcribing_wake_detector import TranscribingWakeWordDetector, WakeProbeRules
from agent.wake.wake_judge import PhraseRecognizer, WakeJudgeRules
from agent.wake.wake_phrase import WakePhrase
from agent.wake.whisper_phrase_recognizer import PhraseModelOptions, WhisperPhraseRecognizer
from shared.config.paths import resolve_project_path
from shared.config.settings import AgentAudioSettings, AgentVoiceSettings, AgentWakeSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Voice:
    """
    조립한 음성 대화와 그에 딸린 것.

    @param session: 음성 대화
    @param wake_word: 호출어 감지기. 끝낼 때 닫습니다.
    @param microphone: 마이크. 끝낼 때 닫습니다.
    @param speaker: 프라이데이의 음성과 응답음을 내는 스피커
    @param alarm_speaker: 알람음을 내는 스피커. 음성과 겹쳐도 되게 따로 둡니다.
    @param test_speaker: 시험 소리를 내는 스피커
    @param device_control: 소리 장치의 상태를 알리고 장치를 바꾸는 처리기(첫 설정 화면이 씁니다)
    @param listening_settings: 호출어 감도와 이어서 듣는 시간을 알리고 바꾸는 처리기(설정 창이 씁니다)
    """

    session: VoiceSession
    wake_word: TranscribingWakeWordDetector
    microphone: StreamMicrophone
    speaker: StreamSpeaker
    alarm_speaker: StreamSpeaker
    test_speaker: StreamSpeaker
    device_control: AudioDeviceControl
    listening_settings: ListeningSettingsControl

    def close(self) -> None:
        """장치와 인식 스레드를 놓아줍니다."""
        self.wake_word.close()
        self.microphone.close()
        self.speaker.close()
        self.alarm_speaker.close()
        self.test_speaker.close()


def build_wake_probe_rules(wake: AgentWakeSettings, voice: AgentVoiceSettings) -> WakeProbeRules:
    """
    설정으로 호출어 감지기의 시간 값을 만듭니다.

    @param wake: 호출어 설정
    @param voice: 듣기 설정. 말의 시작으로 보는 길이는 듣기와 같은 값을 씁니다.
    @returns: 감지기에 넘길 값
    """
    return WakeProbeRules(
        speech_start_seconds=voice.speech_start_seconds,
        speech_end_seconds=wake.speech_end_seconds,
        probe_seconds=wake.probe_seconds,
        pre_roll_seconds=wake.pre_roll_seconds,
        more_speech_seconds=wake.more_speech_seconds,
        result_wait_seconds=wake.result_wait_seconds,
    )


def build_wake_judge_rules(wake: AgentWakeSettings) -> WakeJudgeRules:
    """
    설정으로, 호출인지 가릴 때 한 번 더 받아 적어 견주는 기준을 만듭니다.

    @param wake: 호출어 설정
    @returns: 감지기에 넘길 값
    """
    return WakeJudgeRules(
        doubt_no_speech_probability=wake.doubt_no_speech_probability,
        confirm_similarity=wake.confirm_similarity,
        unhinted_similarity=wake.unhinted_similarity,
    )


def build_phrase_recognizer(wake: AgentWakeSettings) -> WhisperPhraseRecognizer:
    """
    설정으로 호출어를 가리는 인식기를 만듭니다. 모델은 아직 읽지 않습니다.

    @param wake: 호출어 설정
    @returns: 인식기
    """
    # 설치 파일에 함께 담긴 모델이 있으면 그 폴더를 읽어, 처음 켰을 때도 내려받지 않고 바로 듣습니다.
    bundled = wake.bundled_model_dir
    options = PhraseModelOptions(
        model=wake.model if bundled is None else str(bundled),
        device=wake.model_device,
        compute_type=wake.model_compute_type,
        cpu_threads=wake.model_cpu_threads,
        cache_dir=wake.resolved_model_cache_dir,
        language=wake.language,
        # 호출어의 첫 꼴을 인식기에 미리 알려 줘, 낯선 낱말을 다른 말로 받아 적는 일을 줄입니다.
        # 이 힌트 때문에 생기는 잘못된 호출은 `WakeJudge`가 한 번 더 받아 적어 거릅니다.
        hint=wake.forms[0],
    )
    return WhisperPhraseRecognizer(options)


def with_echo_cancellation(
    streams: SoundSystem,
    *,
    is_enabled: bool,
    build_engine: Callable[[], EchoEngine | None] = build_echo_engine,
) -> SoundSystem:
    """
    소리 흐름에 반향 제거를 끼웁니다(HST-AUD-03).

    @param streams: 소리 흐름을 열고 장치를 고르는 구현
    @param is_enabled: 반향 제거를 쓸지
    @param build_engine: 반향 제거 엔진을 만드는 함수
    @returns: 반향을 지우는 소리 흐름. 끄기로 했거나 엔진을 쓸 수 없으면 받은 그대로
    """
    if not is_enabled:
        return streams
    engine = build_engine()
    if engine is None:
        return streams
    return EchoCancellingStreams(streams, EchoPath(engine))


def build_sound_ducker(
    audio: AgentAudioSettings, build_volumes: Callable[[], ProgramVolumes | None]
) -> SoundDucker | None:
    """
    말하는 동안 다른 프로그램의 소리를 낮추는 처리기를 만듭니다(VR-17).

    @param audio: 소리 설정
    @param build_volumes: 다른 프로그램의 음량을 다루는 구현을 만드는 함수
    @returns: 처리기. 이 운영체제에서 음량을 다룰 수 없으면 None. 설정으로 껐으면 꺼 둔 채로 만듭니다(설정 창에서 켤 수 있음).
    """
    volumes = build_volumes()
    if volumes is None:
        return None
    return SoundDucker(
        volumes,
        DuckingStateFile(resolve_project_path(audio.ducking_state_path)),
        ratio=audio.ducking_ratio,
        restore_delay_seconds=audio.ducking_restore_seconds,
        is_enabled=audio.ducking_enabled,
    )


def build_voice(
    settings: AgentSettings,
    link: VoiceLink,
    *,
    streams: SoundSystem | None = None,
    recognizer: PhraseRecognizer | None = None,
    build_engine: Callable[[], EchoEngine | None] = build_echo_engine,
    build_volumes: Callable[[], ProgramVolumes | None] = build_program_volumes,
) -> Voice | None:
    """
    설정대로 음성 대화를 조립합니다.

    @param settings: 호스트 에이전트 설정
    @param link: 백엔드 연결
    @param streams: 소리 흐름을 열고 장치를 고르는 구현. 비우면 이 PC의 소리 장치를 씁니다.
    @param recognizer: 호출어를 가리는 인식기. 비우면 설정의 모델로 만듭니다.
    @param build_engine: 반향 제거 엔진을 만드는 함수. None을 내주면 반향 제거 없이 돕니다.
    @param build_volumes: 다른 프로그램의 음량을 다루는 구현을 만드는 함수. None을 내주면 다른 소리를 낮추지 않습니다.
    @returns: 조립한 음성 대화. 소리 장치를 쓰지 않기로 했거나 쓸 수 없으면 None
    """
    # 1) 소리 장치를 쓸 수 있는지 봅니다.
    if not settings.audio.enabled:
        logger.info("소리 장치를 쓰지 않도록 설정돼 있어 음성 대화 없이 돕니다.")
        return None
    if streams is None:
        if not has_sound_library():
            logger.warning("소리 장치를 다루는 프로그램(PortAudio)이 없어 음성 대화 없이 돕니다.")
            return None
        streams = PortAudioStreams(
            input_device=settings.audio.input_device, output_device=settings.audio.output_device
        )

    streams = with_echo_cancellation(
        streams, is_enabled=settings.audio.echo_cancellation, build_engine=build_engine
    )

    # 2) 말소리 감지 모델을 읽습니다. 음성 대화와 호출어 감지기가 하나씩 따로 씁니다.
    try:
        model_path = settings.wake.vad_model_path or bundled_model_path()
        speech_detector = SileroSpeechDetector(
            SileroSpeechModel(model_path),
            sample_rate=VAD_SAMPLE_RATE,
            threshold=settings.wake.vad_threshold,
        )
        wake_speech_detector = SileroSpeechDetector(
            SileroSpeechModel(model_path),
            sample_rate=VAD_SAMPLE_RATE,
            threshold=settings.wake.vad_threshold,
        )
    except SpeechModelError as error:
        logger.warning("%s 음성 대화 없이 돕니다.", error)
        return None

    # 3) 장치와 감지기를 만듭니다. 마이크의 토막은 말소리 감지 모델의 창과 같은 길이로 받습니다.
    microphone = StreamMicrophone(
        streams, sample_rate=VAD_SAMPLE_RATE, frame_samples=WINDOW_SAMPLES
    )
    speaker = StreamSpeaker(streams)
    alarm_speaker = StreamSpeaker(streams)
    test_speaker = StreamSpeaker(streams)
    device_control = AudioDeviceControl(
        devices=streams,
        microphone=microphone,
        speakers=[speaker, alarm_speaker],
        test_speaker=test_speaker,
    )
    # 호출어 일치 문턱은 설정 창에서 바꾸므로 감지기와 듣기 설정이 같은 것을 씁니다.
    wake_phrase = WakePhrase(settings.wake.forms)
    wake_word = TranscribingWakeWordDetector(
        sample_rate=VAD_SAMPLE_RATE,
        speech_detector=wake_speech_detector,
        recognizer=recognizer or build_phrase_recognizer(settings.wake),
        phrase=wake_phrase,
        rules=build_wake_probe_rules(settings.wake, settings.voice),
        judge_rules=build_wake_judge_rules(settings.wake),
        logs_text=settings.logging.speech_text,
    )

    # 4) 음성 대화를 묶습니다.
    ducker = build_sound_ducker(settings.audio, build_volumes)
    session = VoiceSession(
        link,
        microphone,
        speaker,
        wake_word,
        speech_detector,
        build_listening_rules(settings.voice),
        device_retry_seconds=settings.voice.device_retry_seconds,
        wake_tone=build_wake_tone(settings.wake.tone_volume),
        failure_tone=build_failure_tone(settings.audio.failure_tone_volume),
        ducker=ducker,
    )
    return Voice(
        session=session,
        wake_word=wake_word,
        microphone=microphone,
        speaker=speaker,
        alarm_speaker=alarm_speaker,
        test_speaker=test_speaker,
        device_control=device_control,
        listening_settings=ListeningSettingsControl(
            session=session,
            detectors=[speech_detector, wake_speech_detector],
            base_threshold=settings.wake.vad_threshold,
            phrase=wake_phrase,
            wake_match=settings.wake.match,
            other_sounds=ducker,
            wake_word=wake_word,
        ),
    )
