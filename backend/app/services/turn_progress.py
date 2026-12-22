"""
@file turn_progress.py
@description service 계층(SVC-TOOL) — 턴 하나가 도구로 어디까지 했는지를 적어 두고, 멈췄을 때의 보고를 만듭니다(AG-03).
@module backend.app.services.turn_progress

도구 게이트웨이가 호출마다 단계를 적고, 대화 서비스와 음성 턴 서비스가 턴이 멈췄을 때 읽습니다.
사용자가 "그만"이라고 하면 무엇을 마쳤고 무엇을 하지 않았는지 알려야 하기 때문입니다.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit

from harness.messages import SourceRef, StopReport
from shared.domain.tools import ExecutionOutcome

# 보고 하나에서 갈래마다 이름을 드는 최대 수. 넘는 것은 수만 말합니다.
MAX_REPORTED_TITLES = 3

# 답 하나의 아래에 보이는 출처의 최대 수.
MAX_TURN_SOURCES = 6

# 모델에 남기는 알림의 문장.
_NOTE_HEAD = "사용자가 이 요청을 도중에 멈췄습니다."
_NOTE_DONE = "마친 일: {titles}."
_NOTE_FAILED = "실패한 일: {titles}."
_NOTE_UNFINISHED = "하던 중에 멈춰 끝났는지 알 수 없는 일: {titles}."
_NOTE_SKIPPED = "하지 않은 일: {titles}."
_NOTE_TAIL = "사용자가 다시 시키기 전에는 멈춘 일을 이어서 하지 않습니다."


class StepState(StrEnum):
    """도구 호출 하나가 지금 어디에 있는지."""

    # 수행하기 전입니다(승인을 기다리거나 먼저 할 말을 들려주는 중).
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    # 수행하던 중에 멈췄습니다. 끝났는지 알 수 없습니다.
    UNFINISHED = "unfinished"
    SKIPPED = "skipped"


# 수행을 시작하지 않고 끝난 결과.
_SKIPPED_OUTCOMES = frozenset(
    {
        ExecutionOutcome.DENIED,
        ExecutionOutcome.REFUSED,
        ExecutionOutcome.APPROVAL_TIMED_OUT,
        ExecutionOutcome.CANCELLED,
        ExecutionOutcome.INVALID,
    }
)


@dataclass
class TurnStep:
    """
    턴이 하려던 일 하나.

    @param title: 사용자에게 보이는 일의 이름("기억 지우기")
    @param state: 지금 어디에 있는지
    """

    title: str
    state: StepState = StepState.PENDING

    def start(self) -> None:
        """수행을 시작했음을 적습니다."""
        self.state = StepState.RUNNING

    def close(self, outcome: ExecutionOutcome) -> None:
        """
        호출이 끝났거나 멈췄을 때, 어떻게 끝났는지 적습니다.

        @param outcome: 활동 기록에 남기는 결과
        """
        was_running = self.state is StepState.RUNNING
        if outcome is ExecutionOutcome.SUCCEEDED:
            self.state = StepState.DONE
        elif outcome is ExecutionOutcome.FAILED:
            self.state = StepState.FAILED
        elif outcome is ExecutionOutcome.TIMED_OUT:
            # 시간 제한을 넘긴 일은 끝났는지 알 수 없습니다.
            self.state = StepState.UNFINISHED
        elif was_running:
            # 수행하던 중에 턴이 멈췄습니다.
            self.state = StepState.UNFINISHED
        elif outcome in _SKIPPED_OUTCOMES:
            self.state = StepState.SKIPPED


def _site_and_title(source: SourceRef) -> tuple[str, str]:
    """
    자료가 같은 글인지 견줄 값(사이트와 제목)을 만듭니다. 'www.'와 대소문자, 빈칸의 차이는 보지 않습니다.

    @param source: 웹 자료
    @returns: (사이트 이름, 제목)
    """
    site = (urlsplit(source.url).hostname or "").removeprefix("www.").casefold()
    title = " ".join(source.title.split()).casefold()
    return site, title


@dataclass
class TurnProgress:
    """턴 하나가 도구로 한 일과 찾아본 자료를 순서대로 적어 둔 것."""

    steps: list[TurnStep] = field(default_factory=list)
    sources: list[SourceRef] = field(default_factory=list)

    def cite(self, sources: tuple[SourceRef, ...]) -> None:
        """
        도구가 찾아본 웹 자료를 적습니다. 같은 주소는 한 번만, 정해 둔 수까지만 적습니다.

        @param sources: 도구의 결과가 나온 자료
        """
        known = {source.url for source in self.sources}
        # 주소만 조금 다른 같은 글(같은 사이트의 같은 제목)이 두 줄로 보이지 않게 합니다.
        known_titles = {_site_and_title(source) for source in self.sources}
        for source in sources:
            if len(self.sources) >= MAX_TURN_SOURCES:
                return
            if source.url in known or _site_and_title(source) in known_titles:
                continue
            known.add(source.url)
            known_titles.add(_site_and_title(source))
            self.sources.append(source)

    def begin(self, title: str) -> TurnStep:
        """
        하려는 일 하나를 적습니다.

        @param title: 사용자에게 보이는 일의 이름
        @returns: 적어 둔 단계. 게이트웨이가 수행하면서 상태를 바꿉니다.
        """
        step = TurnStep(title=title)
        self.steps.append(step)
        return step

    def _titles(self, *states: StepState) -> tuple[str, ...]:
        """그 상태에 있는 일의 이름을 순서대로, 겹치지 않게 모읍니다."""
        titles = [step.title for step in self.steps if step.state in states]
        return tuple(dict.fromkeys(titles))

    def report(self) -> StopReport | None:
        """
        지금 멈춘다면 알릴 보고를 만듭니다.

        @returns: 한 일과 하지 않은 일. 도구를 쓰지 않은 턴이면 None
        """
        if not self.steps:
            return None
        return StopReport(
            done=self._titles(StepState.DONE),
            failed=self._titles(StepState.FAILED),
            # 수행 중인 일은 멈추면 끝났는지 알 수 없는 일이 됩니다.
            unfinished=self._titles(StepState.RUNNING, StepState.UNFINISHED),
            # 아직 수행하기 전인 일은 멈추면 하지 않은 일이 됩니다.
            skipped=self._titles(StepState.PENDING, StepState.SKIPPED),
        )


def join_titles(titles: tuple[str, ...]) -> str:
    """
    일의 이름을 한 줄로 잇습니다. 많으면 앞의 몇 개만 들고 나머지는 수로 적습니다.

    @param titles: 일의 이름
    @returns: "기억 찾기, 기억 지우기 외 2가지" 꼴의 글
    """
    shown = ", ".join(titles[:MAX_REPORTED_TITLES])
    rest = len(titles) - MAX_REPORTED_TITLES
    if rest > 0:
        return f"{shown} 외 {rest}가지"
    return shown


def stop_note(report: StopReport) -> str:
    """
    멈춘 턴을 대화 기록에 남길 때, 다음 턴의 모델이 읽을 알림을 만듭니다.

    멈춘 턴의 도구 호출과 결과는 기록에 남지 않으므로, 이 알림이 없으면 모델은 무엇이 이미
    수행됐는지 모릅니다.

    @param report: 멈출 때까지 한 일
    @returns: 알림의 글
    """
    sentences = [_NOTE_HEAD]
    parts = (
        (_NOTE_DONE, report.done),
        (_NOTE_FAILED, report.failed),
        (_NOTE_UNFINISHED, report.unfinished),
        (_NOTE_SKIPPED, report.skipped),
    )
    for template, titles in parts:
        if titles:
            sentences.append(template.format(titles=", ".join(titles)))
    sentences.append(_NOTE_TAIL)
    return " ".join(sentences)
