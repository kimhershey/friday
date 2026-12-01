"""
@file reasoning_splitter.py
@description 출력 해석(HRN-PARSE-01) — 답 안에 표시로 섞여 오는 추론 내용을 답과 갈라냅니다.
@module harness.parsing.reasoning_splitter

엔진이 추론 내용을 따로 나눠 주지 않는 모델에 씁니다. 표시 문자열이 조각 사이에 걸쳐 와도
놓치지 않도록, 표시의 앞부분일 수 있는 꼬리는 다음 조각이 올 때까지 쥐고 있습니다.
"""

from harness.engines.ports import ReasoningDelta, TextDelta


class ReasoningMarkerSplitter:
    """
    표시 문자열로 추론 내용과 답을 가르는 분리기.

    @param open_marker: 추론 내용이 시작되는 표시
    @param close_marker: 추론 내용이 끝나는 표시
    """

    def __init__(self, open_marker: str, close_marker: str) -> None:
        self._open_marker = open_marker
        self._close_marker = close_marker
        self._buffer = ""
        self._inside = False

    def _emit(self, text: str) -> list[TextDelta | ReasoningDelta]:
        """지금 상태에 맞는 종류로 글 조각을 만듭니다."""
        if not text:
            return []
        if self._inside:
            return [ReasoningDelta(text)]
        return [TextDelta(text)]

    def _held_length(self, marker: str) -> int:
        """버퍼의 꼬리 가운데 표시의 앞부분일 수 있는 길이를 셉니다."""
        longest = min(len(marker) - 1, len(self._buffer))
        for length in range(longest, 0, -1):
            if marker.startswith(self._buffer[-length:]):
                return length
        return 0

    def feed(self, text: str) -> list[TextDelta | ReasoningDelta]:
        """
        글 조각을 받아, 종류가 정해진 조각들을 내줍니다.

        @param text: 엔진이 준 글 조각
        """
        self._buffer += text
        events: list[TextDelta | ReasoningDelta] = []

        while True:
            marker = self._close_marker if self._inside else self._open_marker
            position = self._buffer.find(marker)

            # 표시가 없으면 표시의 앞부분일 수 있는 꼬리만 남기고 내보냅니다.
            if position < 0:
                held = self._held_length(marker)
                ready_length = len(self._buffer) - held
                events.extend(self._emit(self._buffer[:ready_length]))
                self._buffer = self._buffer[ready_length:]
                return events

            # 표시를 만나면 그 앞까지 내보내고 상태를 바꿉니다.
            events.extend(self._emit(self._buffer[:position]))
            self._buffer = self._buffer[position + len(marker) :]
            self._inside = not self._inside

    def flush(self) -> list[TextDelta | ReasoningDelta]:
        """스트림이 끝났을 때 쥐고 있던 꼬리를 내보냅니다."""
        events = self._emit(self._buffer)
        self._buffer = ""
        return events
