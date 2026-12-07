"""
@file device_control.py
@description 소리(HST-AUD) — 백엔드의 요청으로 소리 장치의 상태를 알리고, 쓸 장치를 바꾸고, 시험 소리를 냅니다.
@module agent.audio.device_control

첫 설정 화면의 "마이크와 스피커" 단계(UI-18)가 씁니다. 마이크는 호출어를 들으려고 늘 열려 있으므로,
장치를 바꾸면 그 자리에서 다시 엽니다. 열지 못하면 앞의 장치로 되돌립니다.
스피커는 닫아 두면 다음 소리부터 새 장치로 열립니다.
"""

import logging
from collections.abc import Sequence
from typing import Protocol

from agent.audio.ports import AudioDeviceError, Speaker
from agent.audio.sound_streams import SoundDeviceNames, SoundDevices
from agent.audio.wake_tone import WAKE_TONE_SAMPLE_RATE, Tone, build_tone
from agent.control.ports import ControlError
from shared.protocol.host_audio import (
    DEVICE_NAME_MAX_CHARACTERS,
    DEVICES_MAX,
    AudioSelectArguments,
    AudioStatusData,
    AudioTestToneData,
)
from shared.protocol.host_control import ControlErrorCode, NoArguments

logger = logging.getLogger(__name__)

# 시험 소리: 올라가는 세 음(Hz, 초). 호출 응답음과 헷갈리지 않게 더 길고 낮게 시작합니다.
_TEST_NOTES = ((523.25, 0.18), (659.25, 0.18), (783.99, 0.26))
# 시험 소리의 크기(0~1). 응답음을 꺼 둔 PC에서도 들려야 하므로 설정을 따르지 않습니다.
_TEST_VOLUME = 0.4
_PCM_SAMPLE_BYTES = 2

_UNKNOWN_DEVICE = "그런 이름의 소리 장치가 없습니다."
_INPUT_FAILED = "그 마이크를 열지 못해 앞의 마이크를 그대로 씁니다."
_TONE_FAILED = "스피커로 소리를 내지 못했습니다."


class RestartableMicrophone(Protocol):
    """장치를 바꿀 때 다시 열 수 있고, 들어오는 소리의 크기를 알려 주는 마이크."""

    @property
    def is_open(self) -> bool:
        """흐름이 열려 있는지."""
        ...

    @property
    def recent_level(self) -> int:
        """방금 들어온 가장 큰 소리(0~255)."""
        ...

    def open(self) -> None:
        """흐름이 없으면 엽니다."""
        ...

    def restart(self) -> None:
        """열려 있는 흐름을 닫고 바로 다시 엽니다. 열지 못하면 닫힌 채로 남습니다."""
        ...


class ClosableSpeaker(Speaker, Protocol):
    """장치를 바꿀 때 닫을 수 있는 스피커."""

    def close(self) -> None:
        """흐름을 닫습니다. 다음 소리에서 다시 엽니다."""
        ...


def build_test_tone() -> Tone:
    """
    시험 소리를 만듭니다.

    @returns: 스피커로 낼 소리
    """
    return build_tone(_TEST_NOTES, _TEST_VOLUME)


def _listable(names: Sequence[str]) -> list[str]:
    """규약에 실을 수 있는 이름만 남깁니다(너무 긴 이름과 넘치는 장치는 뺍니다)."""
    kept = [name for name in names if len(name) <= DEVICE_NAME_MAX_CHARACTERS]
    return kept[:DEVICES_MAX]


class AudioDeviceControl:
    """소리 장치의 상태, 고르기, 시험 소리를 맡는 처리기."""

    def __init__(
        self,
        *,
        devices: SoundDevices,
        microphone: RestartableMicrophone,
        speakers: Sequence[ClosableSpeaker],
        test_speaker: ClosableSpeaker,
    ) -> None:
        """
        @param devices: 장치의 목록을 읽고 고르는 구현
        @param microphone: 듣는 데 쓰는 마이크
        @param speakers: 소리를 내는 스피커들. 스피커 장치를 바꾸면 닫아, 다음 소리부터 새 장치로 열게 합니다.
        @param test_speaker: 시험 소리를 내는 스피커. 프라이데이의 음성과 겹쳐도 되게 따로 둡니다.
        """
        self._devices = devices
        self._microphone = microphone
        self._speakers = [*speakers, test_speaker]
        self._test_speaker = test_speaker
        self._tone = build_test_tone()

    async def status(self, _arguments: NoArguments) -> AudioStatusData:
        """소리 장치의 지금 상태를 알립니다. 목록을 읽지 못하면 빈 목록으로 답합니다."""
        return self._read_status()

    async def select(self, arguments: AudioSelectArguments) -> AudioStatusData:
        """
        쓸 장치를 바꾸고, 바꾼 뒤의 상태를 알립니다.

        @raises ControlError: 그런 장치가 없거나, 고른 마이크를 열지 못했을 때
        """
        # 1) 목록에 있는 이름인지 봅니다. 빈 글(기본 장치)은 언제나 됩니다.
        names = self._list_devices()
        if arguments.input and arguments.input not in names.inputs:
            raise ControlError(ControlErrorCode.INVALID_ARGUMENTS, _UNKNOWN_DEVICE)
        if arguments.output and arguments.output not in names.outputs:
            raise ControlError(ControlErrorCode.INVALID_ARGUMENTS, _UNKNOWN_DEVICE)

        # 2) 마이크를 바꿉니다. 열려 있으면 그 자리에서 다시 엽니다.
        if arguments.input is not None and arguments.input != self._devices.input_device:
            self._change_input(arguments.input)

        # 3) 스피커를 바꿉니다. 열려 있던 흐름은 닫아 다음 소리부터 새 장치로 나가게 합니다.
        if arguments.output is not None and arguments.output != self._devices.output_device:
            self._devices.select(output_device=arguments.output)
            for speaker in self._speakers:
                speaker.close()
        return self._read_status()

    async def test_tone(self, _arguments: NoArguments) -> AudioTestToneData:
        """
        고른 스피커로 시험 소리를 냅니다. 소리가 다 난 뒤에 돌아옵니다.

        @raises ControlError: 스피커로 소리를 내지 못했을 때
        """
        try:
            await self._test_speaker.play(self._tone.audio, self._tone.sample_rate)
            await self._test_speaker.flush()
        except AudioDeviceError as error:
            raise ControlError(ControlErrorCode.FAILED, _TONE_FAILED) from error
        seconds = len(self._tone.audio) / _PCM_SAMPLE_BYTES / WAKE_TONE_SAMPLE_RATE
        return AudioTestToneData(seconds=seconds)

    def _change_input(self, name: str) -> None:
        """마이크 장치를 바꾸고 다시 엽니다. 열지 못하면 앞의 장치로 되돌립니다."""
        previous = self._devices.input_device
        self._devices.select(input_device=name)
        try:
            self._microphone.restart()
        except AudioDeviceError as error:
            self._devices.select(input_device=previous)
            try:
                self._microphone.open()
            except AudioDeviceError:
                # 앞의 장치도 열리지 않습니다. 듣는 쪽이 다음 읽기에서 다시 엽니다.
                logger.warning("마이크를 앞의 장치로 되돌리지 못했습니다")
            raise ControlError(ControlErrorCode.FAILED, _INPUT_FAILED) from error

    def _list_devices(self) -> SoundDeviceNames:
        try:
            return self._devices.list_devices()
        except AudioDeviceError:
            logger.warning("소리 장치의 목록을 읽지 못했습니다")
            return SoundDeviceNames()

    def _read_status(self) -> AudioStatusData:
        names = self._list_devices()
        return AudioStatusData(
            inputs=_listable(names.inputs),
            outputs=_listable(names.outputs),
            input=self._devices.input_device[:DEVICE_NAME_MAX_CHARACTERS],
            output=self._devices.output_device[:DEVICE_NAME_MAX_CHARACTERS],
            microphone_open=self._microphone.is_open,
            microphone_level=self._microphone.recent_level,
        )
