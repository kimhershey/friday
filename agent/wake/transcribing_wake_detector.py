"""
@file transcribing_wake_detector.py
@description 호출과 듣기(HST-WAKE-01) — 말의 첫머리를 작은 음성 인식기로 받아 적어 호출어인지 가리는 감지기입니다.
@module agent.wake.transcribing_wake_detector

한국어 호출어의 전용 모델이 없어도 쓸 수 있는 방식입니다. 말소리가 시작되면 첫머리만 모아
인식기에 맡기고, 받아 적은 글이 호출어로 시작하면 호출로 봅니다.

- 인식은 시간이 걸리므로 다른 스레드에서 하고, `detect`는 토막을 받아 두고 바로 돌아옵니다.
  결과가 나온 뒤의 첫 토막에서 알립니다.
- 말 한 번에 한 번만 인식합니다. 호출어가 아니었으면 그 말이 끝날 때까지 다시 보지 않습니다.
- 처음 켰을 때는 인식 모델을 내려받고 읽느라 몇 분이 걸릴 수 있습니다. 그동안(`is_ready`가 False)은
  말을 인식에 맡기지 않고 넘기며, 화면이 "호출어 준비 중"을 보일 수 있게 준비 여부를 알려 줍니다.
  모델을 읽지 못했는지까지는 `readiness`(준비 중, 준비됨, 읽지 못함)로 알립니다.
- 받아 적은 글로 호출인지 가리는 일은 `WakeJudge`가 맡습니다. 음악이나 효과음에서 인식기가 호출어를
  지어내는 일과 호출어를 빼고 받아 적는 일을 막으려고, 필요하면 한 번 더 받아 적어 견줍니다.
- 인식을 기다리는 동안 이어진 말이 잘리지 않게, 그 말의 소리를 결과가 나올 때까지만 들고 있습니다.
  호출어였으면 호출어부터 지금까지의 소리를 함께 내주고(VR-03), 아니었으면 바로 버립니다.
  저장하지 않고, 호출어가 아닌 말은 이 프로세스 밖으로 나가지 않습니다(NF-07).
"""

import enum
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

from agent.wake.ports import SpeechDetector, WakeHit
from agent.wake.speech_gate import GateChange, SpeechGate
from agent.wake.wake_judge import (
    HeardPhrase,
    PhraseRecognizer,
    WakeBasis,
    WakeJudge,
    WakeJudgement,
    WakeJudgeRules,
)
from agent.wake.wake_phrase import WakePhrase
from shared.domain.listening import WakeReadiness

logger = logging.getLogger(__name__)

_PCM_SAMPLE_BYTES = 2


# 가린 까닭을 로그에 적는 말.
_BASIS_NOTES = {
    WakeBasis.HINTED: "말소리가 또렷함",
    WakeBasis.CONFIRMED: "말소리가 흐려 다시 받아 적어 확인함",
    WakeBasis.UNHINTED: "다시 받아 적은 글에 호출어가 있음",
    WakeBasis.DOUBTED: "말소리가 흐리고 다시 받아 적은 글이 호출어와 다름",
    WakeBasis.NO_WAKE_WORD: "호출어가 없음",
}


@dataclass(frozen=True)
class WakeProbeRules:
    """
    첫머리를 얼마나 모아 인식할지 정하는 값. 단위는 초입니다.

    @param speech_start_seconds: 말소리가 이만큼 이어지면 말이 시작된 것으로 봅니다.
    @param speech_end_seconds: 조용함이 이만큼 이어지면 말이 끝난 것으로 봅니다.
    @param probe_seconds: 말이 시작된 뒤 이만큼 모이면 인식합니다. 호출어 한 마디가 들어갈 길이입니다.
    @param pre_roll_seconds: 말의 시작을 알아채기 전의 소리를 이만큼 함께 넘깁니다(첫 소리가 잘리지 않게).
    @param more_speech_seconds: 인식에 맡긴 뒤에도 말소리가 이만큼 더 들렸으면, 호출어 뒤에 말이
        이어진 것으로 봅니다.
    @param result_wait_seconds: 인식의 결과를 이만큼 기다려도 오지 않으면 그 말은 버립니다.
    """

    speech_start_seconds: float = 0.15
    speech_end_seconds: float = 0.4
    probe_seconds: float = 1.5
    pre_roll_seconds: float = 0.3
    more_speech_seconds: float = 0.3
    result_wait_seconds: float = 3.0


class _Stage(enum.Enum):
    """말 하나를 다루는 단계."""

    # 말이 없습니다. 직전 소리만 조금 들고 있습니다.
    IDLE = "idle"
    # 말이 시작돼 첫머리를 모으는 중입니다.
    COLLECTING = "collecting"
    # 첫머리를 인식기에 맡기고 결과를 기다리는 중입니다.
    WAITING = "waiting"
    # 이 말은 이미 가렸습니다. 말이 끝날 때까지 다시 보지 않습니다.
    JUDGED = "judged"


class TranscribingWakeWordDetector:
    """
    음성 인식으로 호출어를 가리는 감지기(`WakeWordDetector`의 구현).

    @param sample_rate: 마이크의 표본 주파수(Hz)
    @param speech_detector: 말소리 감지기. 음성 대화가 쓰는 것과 따로 된 것을 줍니다(안에 든 상태가 다름).
    @param recognizer: 첫머리를 받아 적는 인식기
    @param phrase: 호출어의 받아들이는 꼴
    @param rules: 모으는 길이. 주지 않으면 기본값을 씁니다.
    @param judge_rules: 한 번 더 받아 적어 견주는 기준. 주지 않으면 기본값을 씁니다.
    @param logs_text: 받아 적은 글을 로그에 그대로 남길지. 끄면 글자 수만 남깁니다.
    """

    def __init__(
        self,
        *,
        sample_rate: int,
        speech_detector: SpeechDetector,
        recognizer: PhraseRecognizer,
        phrase: WakePhrase,
        rules: WakeProbeRules | None = None,
        judge_rules: WakeJudgeRules | None = None,
        logs_text: bool = False,
    ) -> None:
        self._logs_text = logs_text
        self._sample_rate = sample_rate
        self._speech_detector = speech_detector
        self._recognizer = recognizer
        self._judge = WakeJudge(recognizer, phrase, judge_rules)
        self._rules = rules or WakeProbeRules()
        self._gate = SpeechGate(
            start_seconds=self._rules.speech_start_seconds,
            end_seconds=self._rules.speech_end_seconds,
        )
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wake-probe")
        self._stage = _Stage.IDLE
        # 말이 없는 동안의 직전 소리, 또는 지금 다루는 말의 처음부터의 소리.
        self._frames: list[bytes] = []
        self._pending: Future[WakeJudgement] | None = None
        # 결과를 기다린 시간과, 그동안 더 들린 말소리의 길이(초).
        self._waited_seconds = 0.0
        self._more_speech_seconds = 0.0
        # 결과를 기다리는 동안 새 말이 시작됐으면 그 말이 시작되는 토막의 자리.
        self._next_speech_at: int | None = None
        self._has_reported_failure = False
        # 호출어를 알아들을 준비가 됐는지. 인식하는 스레드가 바꾸고, 듣는 쪽과 설정을 알리는 쪽이 읽습니다.
        # 미리 읽기를 시키지 않았으면 첫 인식에서 모델을 읽으므로 준비된 것으로 둡니다.
        self._readiness_lock = threading.Lock()
        self._readiness = WakeReadiness.READY
        self._has_reported_preparing = False

    @property
    def readiness(self) -> WakeReadiness:
        """호출어를 알아들을 준비가 됐는지: 모델을 읽는 중인지, 부르면 알아듣는지, 모델을 읽지 못했는지."""
        with self._readiness_lock:
            return self._readiness

    @property
    def is_ready(self) -> bool:
        """
        호출어를 가릴 준비가 됐는지. 모델을 미리 읽는 중이면 False입니다.

        읽다가 실패했어도 True입니다. 준비 중이 아니라 쓸 수 없는 것이고, 그것은 `readiness`가 따로 알립니다.
        """
        return self.readiness is not WakeReadiness.PREPARING

    def detect(self, frame: bytes) -> WakeHit | None:
        """
        토막 하나를 받아, 호출어를 들었다는 결과가 나왔는지 알려 줍니다.

        @param frame: 마이크의 PCM 토막
        @returns: 호출어를 들었으면 호출어부터 지금까지의 소리를 담은 결과, 아니면 None.
            한 번 부른 것에 한 번만 냅니다.
        """
        seconds = self._seconds_of(frame)
        is_speech = self._speech_detector.is_speech(frame)
        change = self._gate.update(is_speech, seconds)
        self._frames.append(frame)

        # 1) 말이 없을 때: 직전 소리만 조금 들고 있다가, 말이 시작되면 모으기 시작합니다.
        if self._stage is _Stage.IDLE:
            if change is not GateChange.OPENED:
                self._trim_to(self._rules.pre_roll_seconds)
                return None
            self._stage = _Stage.COLLECTING

        # 2) 이미 가린 말: 끝날 때까지 흘려보냅니다.
        if self._stage is _Stage.JUDGED:
            self._frames.clear()
            if change is GateChange.CLOSED:
                self._stage = _Stage.IDLE
            return None

        # 3) 결과를 기다리는 중: 결과가 나왔으면 가립니다.
        if self._stage is _Stage.WAITING:
            hit = self._watch_result(seconds, is_speech=is_speech, change=change)
            # 호출어가 아니었고 그 사이에 새 말이 시작됐을 때만 아래로 내려가 그 말을 모읍니다.
            if hit is not None or not self._is_at(_Stage.COLLECTING):
                return hit

        # 4) 첫머리가 다 모였거나 말이 일찍 끝났으면 인식기에 맡깁니다.
        is_enough = self._seconds_held() >= self._rules.probe_seconds
        has_ended = not self._gate.is_open
        if not is_enough and not has_ended:
            return None
        # 모델을 아직 읽는 중이면 맡기지 않고 넘깁니다.
        if not self.is_ready:
            self._skip_while_preparing()
            return None
        self._probe()
        return None

    def warm_up(self) -> None:
        """
        인식기가 모델을 미리 읽게 합니다. 기다리지 않고 바로 돌아옵니다.

        모델을 읽는 데 몇 초가 걸려, 미리 읽어 두지 않으면 켠 뒤 첫 호출을 놓칩니다.
        """
        # 조용한 소리를 한 번 받아 적게 합니다. 인식에 쓰는 그 스레드에서 읽으므로 순서가 지켜집니다.
        # 다 읽을 때까지는 준비 중으로 두어, 그동안 부른 말을 인식에 맡기지 않습니다.
        self._has_reported_preparing = False
        self._set_readiness(WakeReadiness.PREPARING)
        silence = bytes(_PCM_SAMPLE_BYTES * self._sample_rate // 10)
        warming = self._worker.submit(self._recognizer.transcribe, silence, self._sample_rate)
        warming.add_done_callback(self._on_warm_up_done)

    def reset(self) -> None:
        """지금까지 들은 것을 잊습니다. 맡겨 둔 인식의 결과도 버립니다."""
        self._gate.reset()
        self._speech_detector.reset()
        self._frames.clear()
        self._stage = _Stage.IDLE
        self._drop_pending()

    def close(self) -> None:
        """인식에 쓰던 스레드를 정리합니다."""
        self.reset()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def _skip_while_preparing(self) -> None:
        """
        모델을 읽는 동안 들어온 말을 가리지 않고 넘깁니다.

        인식에 맡기면 모델을 다 읽을 때까지 뒤에 줄을 서다 기다리는 시간을 넘겨 버려지고,
        로그에는 인식이 느린 것처럼 남습니다. 그래서 맡기지 않고, 그 까닭을 처음 한 번만 남깁니다.
        """
        if not self._has_reported_preparing:
            logger.info("호출어를 가리는 인식 모델을 아직 읽는 중이라 들어온 말을 가리지 않습니다.")
        self._has_reported_preparing = True
        self._frames.clear()
        self._stage = _Stage.JUDGED if self._gate.is_open else _Stage.IDLE

    def _probe(self) -> None:
        """모은 첫머리를 인식기에 맡깁니다. 소리는 결과가 나올 때까지만 들고 있습니다."""
        audio = b"".join(self._frames)
        self._stage = _Stage.WAITING
        self._waited_seconds = 0.0
        self._more_speech_seconds = 0.0
        self._next_speech_at = None
        self._pending = self._worker.submit(self._judge.judge, audio, self._sample_rate)
        self._pending.add_done_callback(self._note_outcome)

    def _on_warm_up_done(self, warming: Future[HeardPhrase]) -> None:
        """모델을 미리 읽은 결과를 남기고, 준비가 됐는지를 바꿉니다. 인식하는 스레드에서 불립니다."""
        if warming.cancelled():
            return
        error = warming.exception()
        if error is None:
            logger.info("호출어를 가리는 인식 모델을 읽었습니다.")
            self._set_readiness(WakeReadiness.READY)
            return
        logger.error("호출어를 들을 수 없습니다. %s", error)
        self._set_readiness(WakeReadiness.FAILED)

    def _note_outcome(self, probing: Future[WakeJudgement]) -> None:
        """
        맡긴 인식이 끝났을 때 준비가 됐는지를 고칩니다. 인식하는 스레드에서 불립니다.

        모델을 읽지 못했다가 나중에 읽히면(인터넷이 돌아옴) 준비된 것으로, 인식이 실패하면 알아듣지
        못하는 것으로 바꿉니다. 기다리다 버린 인식도 끝나면 여기에 닿습니다.
        """
        if probing.cancelled():
            return
        is_ready = probing.exception() is None
        self._set_readiness(WakeReadiness.READY if is_ready else WakeReadiness.FAILED)

    def _set_readiness(self, readiness: WakeReadiness) -> None:
        with self._readiness_lock:
            self._readiness = readiness

    def _watch_result(
        self, seconds: float, *, is_speech: bool, change: GateChange | None
    ) -> WakeHit | None:
        """결과를 기다리는 동안의 토막 하나를 다룹니다. 결과가 나왔으면 가립니다."""
        self._waited_seconds += seconds
        if is_speech:
            self._more_speech_seconds += seconds
        # 맡긴 말이 끝난 뒤 새 말이 시작됐으면 그 자리를 적어 둡니다. 호출어가 아니었을 때 거기서부터 다시 봅니다.
        if change is GateChange.OPENED:
            self._next_speech_at = self._index_back(self._rules.pre_roll_seconds)

        # 1) 결과가 아직이면 더 기다립니다. 너무 늦으면 그 말은 버립니다.
        pending = self._pending
        is_late = self._waited_seconds >= self._rules.result_wait_seconds
        if pending is not None and not pending.done() and not is_late:
            return None

        # 2) 받아 적은 글로 호출인지 가린 결과를 읽습니다.
        rest = None
        if pending is not None and pending.done():
            rest = self._read(pending)
        elif is_late:
            logger.warning(
                "호출어를 가리는 인식이 %.1f초 넘게 걸려 버립니다.", self._waited_seconds
            )
        self._drop_pending()
        if rest is None:
            self._move_on()
            return None

        # 3) 호출어였습니다. 호출어부터 지금까지의 소리를 내주고, 이 말은 다시 보지 않습니다.
        has_more_speech = bool(rest) or (
            self._more_speech_seconds >= self._rules.more_speech_seconds
        )
        hit = WakeHit(
            audio=b"".join(self._frames),
            seconds=self._seconds_held(),
            has_more_speech=has_more_speech,
        )
        self._frames.clear()
        self._stage = _Stage.JUDGED if self._gate.is_open else _Stage.IDLE
        return hit

    def _read(self, pending: Future[WakeJudgement]) -> str | None:
        """끝난 판정에서 호출어 뒤의 말을 꺼냅니다. 호출이 아니거나 인식하지 못했으면 None."""
        if pending.cancelled():
            return None
        error = pending.exception()
        if error is not None:
            # 모델이 없으면 말소리마다 실패합니다. 이어지는 실패는 처음 한 번만 남깁니다.
            if not self._has_reported_failure:
                logger.warning("호출어를 가리는 인식이 실패했습니다: %s", error)
            self._has_reported_failure = True
            return None
        self._has_reported_failure = False
        judgement = pending.result()
        self._log_judgement(judgement)
        return judgement.rest

    def _log_judgement(self, judgement: WakeJudgement) -> None:
        """
        들린 말을 호출어로 보았는지와 그 까닭을 로그에 남깁니다. 불러도 반응이 없거나 잘못 불릴 때 까닭을 가리는 데 씁니다.

        들린 말에는 주변의 대화가 섞일 수 있어, 받아 적은 글은 살피는 설정을 켰을 때만 남깁니다.

        @param judgement: 가린 결과
        """
        verdict = "호출어로 보았습니다" if judgement.is_wake else "호출어로 보지 않았습니다"
        seconds = self._seconds_held()
        note = _BASIS_NOTES[judgement.basis]
        quiet = judgement.no_speech_probability
        heard = judgement.heard.strip()
        again = judgement.heard_again
        if self._logs_text:
            again_text = "" if again is None else f", 다시 받아 적은 글: {again.strip()!r}"
            logger.info(
                "들린 말을 %s (%.1f초, %s, 말이 없을 확률 %.2f, 받아 적은 글: %r%s)",
                verdict,
                seconds,
                note,
                quiet,
                heard,
                again_text,
            )
            return
        again_length = "" if again is None else f", 다시 받아 적은 글 {len(again.strip())}자"
        logger.info(
            "들린 말을 %s (%.1f초, %s, 말이 없을 확률 %.2f, 받아 적은 글 %d자%s)",
            verdict,
            seconds,
            note,
            quiet,
            len(heard),
            again_length,
        )

    def _move_on(self) -> None:
        """호출어가 아니었습니다. 들고 있던 소리를 버리고, 그 사이에 시작된 새 말이 있으면 거기서부터 모읍니다."""
        next_speech_at = self._next_speech_at
        self._next_speech_at = None
        if next_speech_at is not None:
            del self._frames[:next_speech_at]
            self._stage = _Stage.COLLECTING
            return
        self._frames.clear()
        self._stage = _Stage.JUDGED if self._gate.is_open else _Stage.IDLE

    def _is_at(self, stage: _Stage) -> bool:
        return self._stage is stage

    def _drop_pending(self) -> None:
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None

    def _seconds_of(self, frame: bytes) -> float:
        return len(frame) / (_PCM_SAMPLE_BYTES * self._sample_rate)

    def _seconds_held(self) -> float:
        return sum(self._seconds_of(frame) for frame in self._frames)

    def _trim_to(self, seconds: float) -> None:
        """들고 있는 소리를 뒤에서부터 정해 둔 길이만큼만 남깁니다. 지금 토막은 늘 남깁니다."""
        del self._frames[: self._index_back(seconds)]

    def _index_back(self, seconds: float) -> int:
        """지금 토막에서 정해 둔 길이만큼 거슬러 올라간 토막의 자리를 셉니다."""
        index = len(self._frames) - 1
        held_seconds = self._seconds_of(self._frames[index])
        while index > 0:
            earlier_seconds = self._seconds_of(self._frames[index - 1])
            if held_seconds + earlier_seconds > seconds:
                break
            held_seconds += earlier_seconds
            index -= 1
        return index
