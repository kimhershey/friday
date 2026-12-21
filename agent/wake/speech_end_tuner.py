"""
@file speech_end_tuner.py
@description 호출과 듣기(HST-WAKE-02) — 말이 끝났다고 보는 조용함의 길이를 사용자의 말버릇에 맞춰 조절합니다.
@module agent.wake.speech_end_tuner

말하다 잠깐 쉬는 사람은 정해 둔 길이(기본 0.8초)에 말이 끊겨, 문장의 앞부분만 명령으로 넘어갑니다.
이 계산은 두 가지를 보고 길이를 옮깁니다. 장치도 시계도 모르고, 받은 길이로만 셉니다.

- 끊긴 말: 말이 끝났다고 넘긴 직후에 사용자가 곧 다시 말하면, 쉬고 있었을 뿐입니다. 그 쉼보다 조금 길게 빨리 늘립니다.
- 말하는 중의 쉼: 끊기지 않고 지나간 쉼이 지금 길이보다 한참 짧으면 천천히 줄입니다.

길이는 정해 둔 값 아래로 내려가지 않고 한도를 넘지 않습니다. 끄면 정해 둔 값 그대로입니다.
배운 길이는 호스트 에이전트를 다시 띄우면 처음 값으로 돌아갑니다.
"""

# 쉼보다 이만큼 길게 기다립니다(초). 쉼과 똑같은 길이로는 같은 쉼에 다시 끊깁니다.
_MARGIN_SECONDS = 0.2
# 끊긴 말을 봤을 때 앞서 배운 길이에 두는 무게(0~1). 낮을수록 빨리 늘립니다.
_CUT_HISTORY_WEIGHT = 0.6
# 말하는 중의 쉼을 봤을 때 앞서 배운 길이에 두는 무게. 높아서 천천히 줄입니다.
_PAUSE_HISTORY_WEIGHT = 0.9
# 정해 둔 길이의 이 비율보다 짧은 쉼은 낱말 사이의 틈으로 보고 세지 않습니다.
_SHORT_PAUSE_RATIO = 0.5


class SpeechEndTuner:
    """말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮기는 계산."""

    def __init__(
        self, *, base_seconds: float, max_seconds: float, is_enabled: bool = False
    ) -> None:
        """
        @param base_seconds: 정해 둔 길이(초). 배운 길이는 이 아래로 내려가지 않습니다.
        @param max_seconds: 배운 길이의 한도(초). 정해 둔 길이보다 짧으면 정해 둔 길이를 한도로 씁니다.
        @param is_enabled: 조절을 켤지. 끄면 늘 정해 둔 길이입니다.
        """
        self._base_seconds = base_seconds
        self._max_seconds = max(max_seconds, base_seconds)
        self._is_enabled = is_enabled
        self._learned_seconds = base_seconds

    @property
    def is_enabled(self) -> bool:
        """조절이 켜져 있는지."""
        return self._is_enabled

    @property
    def seconds(self) -> float:
        """지금 말 끝으로 보는 조용함의 길이(초)."""
        return self._learned_seconds if self._is_enabled else self._base_seconds

    @property
    def max_seconds(self) -> float:
        """배운 길이의 한도(초). 끊긴 말인지 살피는 시간도 이 안입니다."""
        return self._max_seconds

    def set_enabled(self, is_enabled: bool) -> None:
        """
        조절을 켜거나 끕니다. 끄면 배운 길이를 버리고 정해 둔 길이로 돌아갑니다.

        @param is_enabled: 켜면 True
        """
        self._is_enabled = is_enabled
        if not is_enabled:
            self._learned_seconds = self._base_seconds

    def note_cut(self, pause_seconds: float) -> None:
        """
        말이 끝났다고 넘긴 뒤 사용자가 곧 다시 말했음을 받습니다. 그 쉼을 넘도록 길이를 늘립니다.

        @param pause_seconds: 앞말의 끝에서 다시 말하기까지의 조용함(초)
        """
        self._learn(pause_seconds, history_weight=_CUT_HISTORY_WEIGHT)

    def note_pause(self, pause_seconds: float) -> None:
        """
        말하는 중에 끊기지 않고 지나간 쉼을 받습니다. 지금 길이보다 한참 짧으면 길이를 천천히 줄입니다.

        @param pause_seconds: 쉼의 길이(초)
        """
        if pause_seconds < self._base_seconds * _SHORT_PAUSE_RATIO:
            return
        self._learn(pause_seconds, history_weight=_PAUSE_HISTORY_WEIGHT)

    def _learn(self, pause_seconds: float, *, history_weight: float) -> None:
        """쉼 하나를 배운 길이에 섞습니다. 한도를 넘는 쉼은 다른 말로 보고 세지 않습니다."""
        is_countable = self._is_enabled and 0 < pause_seconds <= self._max_seconds
        if not is_countable:
            return
        target = pause_seconds + _MARGIN_SECONDS
        mixed = history_weight * self._learned_seconds + (1 - history_weight) * target
        self._learned_seconds = min(max(mixed, self._base_seconds), self._max_seconds)
