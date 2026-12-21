"""
@file listening_settings_control.py
@description 음성 대화(HST-WAKE) — 백엔드가 시킨 대로 듣기 설정(호출어 감도와 말소리 문턱, 호출어 일치, 이어서 듣는 시간, 말하는 동안 다른 소리 낮추기)을 알리고 바꿉니다(UI-06, VR-17). 호출어를 알아들을 준비가 됐는지도 함께 알립니다.
@module agent.voice.listening_settings_control

설정 창에서 바꾼 값을 호스트 에이전트를 다시 띄우지 않고 입힙니다. 감도는 말소리 감지기의 문턱을,
이어서 듣는 시간은 듣기 상태 기계의 후속 대기를 바꿉니다. 처음 값은 환경변수의 것입니다.
"""

import logging
from collections.abc import Sequence
from typing import Protocol

from shared.domain.listening import (
    WakeMatch,
    WakeReadiness,
    match_similarity,
    preset_of,
    speech_threshold,
)
from shared.protocol.host_control import NoArguments
from shared.protocol.host_listening import ListeningSetArguments, ListeningStatusData

logger = logging.getLogger(__name__)


class ThresholdDetector(Protocol):
    """문턱을 바꿀 수 있는 말소리 감지기."""

    def set_threshold(self, threshold: float) -> None:
        """말소리로 보는 확률의 문턱을 바꿉니다."""
        ...


class MatchThreshold(Protocol):
    """호출어 일치 문턱을 바꿀 수 있는 호출어. `WakePhrase`가 이 모양입니다."""

    def set_min_similarity(self, value: float) -> None:
        """받아 적은 글이 호출어와 이만큼 비슷해야 받아들입니다(0~1)."""
        ...


class WakeReadinessSource(Protocol):
    """호출어를 알아들을 준비가 됐는지 알려 주는 것. 호출어 감지기가 이 모양입니다."""

    @property
    def readiness(self) -> WakeReadiness:
        """호출어를 알아들을 준비가 됐는지."""
        ...


class FollowUpListener(Protocol):
    """이어서 듣는 시간과 호출 연습을 바꿀 수 있는 음성 대화. `VoiceSession`이 이 모양입니다."""

    @property
    def follow_up_seconds(self) -> float:
        """대답한 뒤 호출어 없이 이어서 듣는 시간(초)."""
        ...

    def set_follow_up_seconds(self, seconds: float) -> None:
        """이어서 듣는 시간을 바꿉니다. 다음 대답부터 따릅니다."""
        ...

    @property
    def is_wake_trial(self) -> bool:
        """호출 연습 중인지."""
        ...

    def set_wake_trial(self, is_on: bool) -> None:
        """호출 연습을 켜거나 끕니다."""
        ...

    @property
    def adapts_speech_end(self) -> bool:
        """말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮기는 중인지."""
        ...

    @property
    def speech_end_seconds(self) -> float:
        """지금 말 끝으로 보는 조용함의 길이(초)."""
        ...

    def set_adapts_speech_end(self, is_on: bool) -> None:
        """말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮길지를 바꿉니다."""
        ...


class OtherSoundsSwitch(Protocol):
    """말하는 동안 다른 소리를 낮출지를 켜고 끌 수 있는 처리기. `SoundDucker`가 이 모양입니다."""

    @property
    def is_enabled(self) -> bool:
        """낮추도록 켜져 있는지."""
        ...

    def set_enabled(self, is_enabled: bool) -> None:
        """낮출지를 바꿉니다."""
        ...


class ListeningSettingsControl:
    """듣기 설정을 알리고 바꾸는 명령의 처리기."""

    def __init__(
        self,
        *,
        session: FollowUpListener,
        detectors: Sequence[ThresholdDetector],
        base_threshold: float,
        phrase: MatchThreshold,
        wake_match: WakeMatch = WakeMatch.STRICT,
        other_sounds: OtherSoundsSwitch | None = None,
        wake_word: WakeReadinessSource | None = None,
    ) -> None:
        """
        @param session: 이어서 듣는 시간을 쥔 음성 대화
        @param detectors: 감도를 입힐 말소리 감지기(음성 대화의 것과 호출어 감지기의 것)
        @param base_threshold: 보통 감도일 때의 문턱(환경변수의 값)
        @param phrase: 일치 문턱을 입힐 호출어
        @param wake_match: 처음의 호출어 일치(환경변수의 값). 호출어에도 이 값을 입혀 둡니다.
        @param other_sounds: 말하는 동안 다른 소리를 낮추는 처리기(VR-17). 이 PC에서 다룰 수 없으면 None
        @param wake_word: 호출어를 알아들을 준비가 됐는지 알려 주는 감지기. 주지 않으면 준비된 것으로 알립니다.
        """
        self._session = session
        self._detectors = tuple(detectors)
        self._base_threshold = base_threshold
        self._threshold = base_threshold
        self._phrase = phrase
        self._match = wake_match
        phrase.set_min_similarity(match_similarity(wake_match))
        self._other_sounds = other_sounds
        self._wake_word = wake_word

    async def status(self, _arguments: NoArguments) -> ListeningStatusData:
        """지금의 듣기 설정을 알립니다."""
        return self._read()

    async def change(self, arguments: ListeningSetArguments) -> ListeningStatusData:
        """
        적은 항목을 바꾸고, 바꾼 뒤의 상태를 알립니다.

        @param arguments: 바꿀 항목. 적지 않은 것은 그대로 둡니다.
        """
        # 1) 감도와 말소리 문턱: 두 감지기의 문턱을 함께 옮깁니다. 숫자로 적었으면 그 값을 따릅니다.
        threshold = arguments.speech_threshold
        if threshold is None and arguments.wake_sensitivity is not None:
            threshold = speech_threshold(self._base_threshold, arguments.wake_sensitivity)
        if threshold is not None:
            self._threshold = round(threshold, 4)
            for detector in self._detectors:
                detector.set_threshold(self._threshold)
            logger.info("말소리 문턱을 바꿨습니다 (%.2f)", self._threshold)

        # 1-1) 호출어 일치.
        if arguments.wake_match is not None:
            self._match = arguments.wake_match
            self._phrase.set_min_similarity(match_similarity(self._match))
            logger.info("호출어 일치를 바꿨습니다 (%s)", self._match.value)

        # 2) 이어서 듣는 시간.
        if arguments.follow_up_seconds is not None:
            self._session.set_follow_up_seconds(arguments.follow_up_seconds)
            logger.info("이어서 듣는 시간을 바꿨습니다 (%.0f초)", arguments.follow_up_seconds)

        # 3) 말하는 동안 다른 소리를 낮출지. 다룰 수 없는 PC에서는 흘려보냅니다.
        if arguments.lowers_other_sounds is not None and self._other_sounds is not None:
            self._other_sounds.set_enabled(arguments.lowers_other_sounds)
            logger.info(
                "말하는 동안 다른 소리를 낮출지를 바꿨습니다 (%s)", arguments.lowers_other_sounds
            )

        # 3-1) 말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮길지.
        if arguments.adapts_speech_end is not None:
            self._session.set_adapts_speech_end(arguments.adapts_speech_end)
            logger.info(
                "말 끝 판단을 말버릇에 맞출지를 바꿨습니다 (%s)", arguments.adapts_speech_end
            )

        # 4) 호출 연습(첫 설정 화면): 호출어를 들으면 응답음만 내고 대기로 돌아갑니다.
        if arguments.wake_trial is not None:
            self._session.set_wake_trial(arguments.wake_trial)
            logger.info("호출 연습을 바꿨습니다 (%s)", arguments.wake_trial)
        return self._read()

    def _read(self) -> ListeningStatusData:
        other_sounds = self._other_sounds
        wake_word = self._wake_word
        readiness = WakeReadiness.READY if wake_word is None else wake_word.readiness
        return ListeningStatusData(
            wake_sensitivity=preset_of(self._base_threshold, self._threshold),
            follow_up_seconds=self._session.follow_up_seconds,
            lowers_other_sounds=None if other_sounds is None else other_sounds.is_enabled,
            speech_threshold=self._threshold,
            wake_match=self._match,
            wake_trial=self._session.is_wake_trial,
            wake_readiness=readiness,
            adapts_speech_end=self._session.adapts_speech_end,
            speech_end_seconds=round(self._session.speech_end_seconds, 2),
        )
